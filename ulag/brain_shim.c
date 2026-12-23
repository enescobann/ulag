/* ulag/brain_shim.c — llama.h üzerinde ince C katmanı (MIMARI §3.2, §4.11). Python tarafı: ulag/brain.py (ctypes).
 *
 * Neden ayrı bir C katmanı: llama_batch ve llama_context_params değerle geçiyor ve sürümden sürüme alan ekliyor; ctypes'ta
 * bunları elle eşlemek kırılgan. Bu katman tutamaç (bs_t *) ve düz tamsayı/işaretçi argümanları verir.
 *
 * İçerik:
 *   bs_init / bs_free        model + bağlam (n_ctx, n_seq_max, n_batch = n_ubatch, kv_unified, flash-attn, n_gpu_layers)
 *   bs_tokenize / bs_piece   token'laştırma; token_to_piece BAYT döndürür (UTF-8 birleştirme Python'da, artımlı çözücüyle)
 *   bs_decode                tek dizide n token; n_batch'lik parçalarla; istenen konumlarda logit istatistikleri
 *                            (P(end), logsumexp, en büyük K) ve isteğe bağlı tam logit satırı — bütün çıkışlar TEK çağrıda
 *   bs_seq_cp / bs_seq_rm / bs_seq_pos_min / bs_seq_pos_max / bs_mem_clear   llama_memory_* sarmalayıcıları
 *   bs_sampler_reset / bs_sample / bs_gen_step   gerçek örnekleyici: presence 1,5 → top_k 20 → temp 0,7 → top_p 0,8 → dist
 *       mode 0 = llama.cpp'nin resmî zinciri (penalties örnekleyicisi bütün sözlükte; ~248 bin hash araması)
 *       mode 1 = hızlı yol: presence cezası yalnız görülmüş token'lara doğrudan uygulanır, ilk K tek geçişte seçilir, sonra
 *                resmî temp → top_p → dist zinciri. Aynı tohumla resmî zincirle aynı token'ı vermesi 74'te sınanır.
 *       mode 2 = açgözlü (ham logit argmax)
 *   bs_log_*                 llama.cpp günlüğü belleğe (M6: n_ctx_seq, kv_unified satırları)
 *   bs_gpu_devices           arka uçta kayıtlı GPU aygıtları (S1 gözden geçirme: CUDA yokken model sessizce CPU'da koşuyor ve günlük
 *                            yine "offloaded 34/34 layers to GPU" diyordu; brain.py bununla GPU'yu doğrular)
 * Derleme: `ulag kur` (ulag/kur.py shim_derle: depodaki llama.cpp b11972 başlıklarıyla gcc, rpath $ORIGIN).
 */
#include "llama.h"
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define BS_MAXK 64

typedef struct {
    struct llama_model *model;
    struct llama_context *ctx;
    const struct llama_vocab *vocab;
    struct llama_batch batch;
    int n_vocab, n_batch;
    /* örnekleyici */
    int top_k; float top_p, temp, presence; uint32_t seed;
    struct llama_sampler *chain_off;   /* resmî: penalties, top_k, temp, top_p, dist */
    struct llama_sampler *chain_tail;  /* hızlı yolun kuyruğu: temp, top_p, dist */
    uint8_t *present; int32_t *present_list; int n_present;
    llama_token_data cand[BS_MAXK];
    llama_token_data *full;            /* resmî zincir için bütün sözlük (llama_sampler_sample'ın kurduğu dizinin aynısı) */
    struct llama_sampler *gram;        /* S9 (23 Ara): araç çağrısı gövdesi dilbilgisi (mode 3); NULL = yok */
    struct llama_sampler *gram_tail;   /* mode 3 kuyruğu: temp, top_p, dist */
    float gram_pres;                   /* mode 3 presence cezası, son 64 belirteçte (llama-server repeat_last_n 64); 0 = yok */
    uint16_t *gram_cnt; int32_t gram_hist[64]; int gram_nh;
} bs_t;

static char *g_log = NULL; static size_t g_log_n = 0, g_log_cap = 0; static int g_verbose = 0;

static void bs_log_cb(enum ggml_log_level level, const char *text, void *ud) {
    (void) ud;
    size_t n = strlen(text);
    if (g_log_n + n + 1 > g_log_cap) {
        size_t cap = g_log_cap ? g_log_cap * 2 : 1 << 16;
        while (cap < g_log_n + n + 1) cap *= 2;
        char *p = (char *) realloc(g_log, cap); if (!p) return;
        g_log = p; g_log_cap = cap;
    }
    memcpy(g_log + g_log_n, text, n); g_log_n += n; g_log[g_log_n] = 0;
    if (g_verbose && (level == GGML_LOG_LEVEL_ERROR || level == GGML_LOG_LEVEL_WARN || g_verbose > 1)) fputs(text, stderr);
}

#ifdef _WIN32                                       /* S11c: Windows'ta clock_gettime yerine QueryPerformanceCounter */
#include <windows.h>
static int64_t now_ns(void) {
    static LARGE_INTEGER f; LARGE_INTEGER c;
    if (!f.QuadPart) QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&c); return (int64_t) ((double) c.QuadPart * 1e9 / (double) f.QuadPart);
}
#else
static int64_t now_ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (int64_t) t.tv_sec * 1000000000LL + t.tv_nsec; }
#endif

size_t bs_log_get(char *buf, size_t len) {
    if (!g_log) { if (len) buf[0] = 0; return 0; }
    size_t n = g_log_n < len - 1 ? g_log_n : len - 1; memcpy(buf, g_log, n); buf[n] = 0; return g_log_n;
}
void bs_log_clear(void) { g_log_n = 0; if (g_log) g_log[0] = 0; }

/* arka uçta kayıtlı GPU (ve tümleşik GPU) aygıtı sayısı; buf'a "ad (açıklama, boş/toplam MiB)" listesi. bs_init'ten sonra çağrılır. */
int bs_gpu_devices(char *buf, int len) {
    int n = 0; size_t off = 0;
    if (buf && len > 0) buf[0] = 0;
    for (size_t i = 0; i < ggml_backend_dev_count(); i++) {
        ggml_backend_dev_t d = ggml_backend_dev_get(i);
        enum ggml_backend_dev_type t = ggml_backend_dev_type(d);
        if (t != GGML_BACKEND_DEVICE_TYPE_GPU && t != GGML_BACKEND_DEVICE_TYPE_IGPU) continue;
        size_t fr = 0, tot = 0; ggml_backend_dev_memory(d, &fr, &tot);
        n++;
        if (buf && len > 0 && off < (size_t) len)
            off += (size_t) snprintf(buf + off, (size_t) len - off, "%s%s (%s, %zu/%zu MiB)", n > 1 ? "; " : "", ggml_backend_dev_name(d),
                                     ggml_backend_dev_description(d), fr >> 20, tot >> 20);
    }
    return n;
}

static void build_chains(bs_t *b) {
    if (b->chain_off) llama_sampler_free(b->chain_off);
    if (b->chain_tail) llama_sampler_free(b->chain_tail);
    struct llama_sampler_chain_params sp = llama_sampler_chain_default_params();
    sp.no_perf = 1;
    b->chain_off = llama_sampler_chain_init(sp);
    /* penalty_last_n = n_ctx: cevap boyunca görülen bütün token'lar (vLLM'in presence_penalty'si gibi yalnız üretilenler; istem accept edilmez) */
    llama_sampler_chain_add(b->chain_off, llama_sampler_init_penalties(b->n_vocab, (int32_t) llama_n_ctx(b->ctx), 1.0f, 0.0f, b->presence));
    llama_sampler_chain_add(b->chain_off, llama_sampler_init_top_k(b->top_k));
    llama_sampler_chain_add(b->chain_off, llama_sampler_init_temp(b->temp));
    llama_sampler_chain_add(b->chain_off, llama_sampler_init_top_p(b->top_p, 1));
    llama_sampler_chain_add(b->chain_off, llama_sampler_init_dist(b->seed));
    b->chain_tail = llama_sampler_chain_init(sp);
    llama_sampler_chain_add(b->chain_tail, llama_sampler_init_temp(b->temp));
    llama_sampler_chain_add(b->chain_tail, llama_sampler_init_top_p(b->top_p, 1));
    llama_sampler_chain_add(b->chain_tail, llama_sampler_init_dist(b->seed));
}

bs_t *bs_init(const char *path, const char *backend_dir, int n_ctx, int n_seq_max, int n_batch, int n_ubatch, int kv_unified, int flash_attn,
              int n_gpu_layers, int n_threads, int vocab_only, int verbose,
              int top_k, float top_p, float temp, float presence, uint32_t seed) {
    g_verbose = verbose;
    llama_log_set(bs_log_cb, NULL);
    static int loaded = 0;   /* b11972 ikilisi devingen arka uçlu (libggml-cuda.so, libggml-cpu-*.so): bir kez yükle */
    if (!loaded) { if (backend_dir && backend_dir[0]) ggml_backend_load_all_from_path(backend_dir); else ggml_backend_load_all(); loaded = 1; }
    llama_backend_init();
    bs_t *b = (bs_t *) calloc(1, sizeof(bs_t)); if (!b) return NULL;
    struct llama_model_params mp = llama_model_default_params();
    mp.n_gpu_layers = n_gpu_layers; mp.vocab_only = vocab_only != 0; mp.load_mtp = 0;
    b->model = llama_model_load_from_file(path, mp);
    if (!b->model) { free(b); return NULL; }
    b->vocab = llama_model_get_vocab(b->model);
    b->n_vocab = llama_vocab_n_tokens(b->vocab);
    if (vocab_only) return b;
    struct llama_context_params cp = llama_context_default_params();
    cp.n_ctx = (uint32_t) n_ctx; cp.n_batch = (uint32_t) n_batch; cp.n_ubatch = (uint32_t) n_ubatch;
    cp.n_seq_max = (uint32_t) n_seq_max; cp.kv_unified = kv_unified != 0;
    cp.flash_attn_type = flash_attn > 0 ? LLAMA_FLASH_ATTN_TYPE_ENABLED : (flash_attn == 0 ? LLAMA_FLASH_ATTN_TYPE_DISABLED : LLAMA_FLASH_ATTN_TYPE_AUTO);
    cp.n_threads = n_threads; cp.n_threads_batch = n_threads;
    cp.n_outputs_max = 0; cp.n_outputs_max_per_seq = 0; cp.no_perf = 1;
    b->ctx = llama_init_from_model(b->model, cp);
    if (!b->ctx) { llama_model_free(b->model); free(b); return NULL; }
    b->n_batch = (int) llama_n_batch(b->ctx);
    b->batch = llama_batch_init(b->n_batch, 0, 1);
    b->top_k = top_k < BS_MAXK ? top_k : BS_MAXK; b->top_p = top_p; b->temp = temp; b->presence = presence; b->seed = seed;
    b->present = (uint8_t *) calloc((size_t) b->n_vocab, 1);
    b->present_list = (int32_t *) malloc(sizeof(int32_t) * (size_t) b->n_vocab);
    b->full = (llama_token_data *) malloc(sizeof(llama_token_data) * (size_t) b->n_vocab);
    build_chains(b);
    return b;
}

void bs_free(bs_t *b) {
    if (!b) return;
    if (b->gram) llama_sampler_free(b->gram);
    if (b->gram_tail) llama_sampler_free(b->gram_tail);
    free(b->gram_cnt);
    if (b->chain_off) llama_sampler_free(b->chain_off);
    if (b->chain_tail) llama_sampler_free(b->chain_tail);
    if (b->ctx) { llama_batch_free(b->batch); llama_free(b->ctx); }
    if (b->model) llama_model_free(b->model);
    free(b->present); free(b->present_list); free(b->full); free(b);
}

int bs_n_vocab(bs_t *b) { return b->n_vocab; }
int bs_n_ctx(bs_t *b) { return (int) llama_n_ctx(b->ctx); }
int bs_n_ctx_seq(bs_t *b) { return (int) llama_n_ctx_seq(b->ctx); }
int bs_n_batch(bs_t *b) { return (int) llama_n_batch(b->ctx); }
int bs_n_ubatch(bs_t *b) { return (int) llama_n_ubatch(b->ctx); }
int bs_n_seq_max(bs_t *b) { return (int) llama_n_seq_max(b->ctx); }
int bs_is_eog(bs_t *b, int32_t tok) { return llama_vocab_is_eog(b->vocab, tok) ? 1 : 0; }

int bs_tokenize(bs_t *b, const char *text, int len, int32_t *out, int n_max, int add_special, int parse_special) {
    return llama_tokenize(b->vocab, text, len, out, n_max, add_special != 0, parse_special != 0);
}

/* bayt parçası; dönüş: yazılan bayt sayısı (negatifse gereken uzunluk) */
int bs_piece(bs_t *b, int32_t tok, char *buf, int len, int special) {
    return llama_token_to_piece(b->vocab, tok, buf, len, 0, special != 0);
}

/* bir logit satırının karar büyüklükleri: logsumexp (double birikim), P(end), en büyük K (azalan) */
static void row_stats(const float *l, int n, int32_t end_tok, int K, float *lse, float *p_end, int32_t *top_ids, float *top_l) {
    float mx = l[0];
    for (int i = 1; i < n; i++) if (l[i] > mx) mx = l[i];
    double s = 0.0;
    for (int i = 0; i < n; i++) s += exp((double) (l[i] - mx));
    double ls = (double) mx + log(s);
    if (lse) *lse = (float) ls;
    if (p_end) *p_end = end_tok >= 0 ? (float) exp((double) l[end_tok] - ls) : -1.0f;
    if (K > 0 && top_ids) {
        int k = 0;
        for (int i = 0; i < n; i++) {
            float v = l[i];
            if (k == K && v <= top_l[K - 1]) continue;
            int j = k < K ? k++ : K - 1;
            while (j > 0 && top_l[j - 1] < v) { top_l[j] = top_l[j - 1]; top_ids[j] = top_ids[j - 1]; j--; }
            top_l[j] = v; top_ids[j] = i;
        }
    }
}

int bs_row_stats(bs_t *b, int idx, int32_t end_tok, int K, float *lse, float *p_end, int32_t *top_ids, float *top_l, float *row) {
    const float *l = llama_get_logits_ith(b->ctx, idx);
    if (!l) return -1;
    row_stats(l, b->n_vocab, end_tok, K, lse, p_end, top_ids, top_l);
    if (row) memcpy(row, l, sizeof(float) * (size_t) b->n_vocab);
    return 0;
}

/* Tek dizide n token: konumlar pos0.. (pos0 < 0 ise pos_max(seq)+1). out_idx[0..n_out) artan token indeksleri; bunlarda logit.
 * Dönüş: 0 başarı; >0/<0 llama_decode kodu (ilk başarısız parçanın); -100 geçersiz argüman.
 * Parça sınırı n_batch'tir; bir parçanın logitleri sonraki parçadan önce istatistiğe/satıra kopyalanır.
 * t_ns: [0] toplam, [1] llama_decode içinde geçen (senkron dahil). n_done: işlenen token sayısı (hata durumunda kısmi). */
int bs_decode(bs_t *b, const int32_t *toks, int n, int seq, int pos0, const int32_t *out_idx, int n_out,
              int32_t end_tok, int K, float *lse, float *p_end, int32_t *top_ids, float *top_l, float *rows,
              int64_t *t_ns, int *n_done) {
    int64_t t0 = now_ns(), td = 0;
    if (n <= 0 || K > BS_MAXK) return -100;
    if (pos0 < 0) pos0 = (int) llama_memory_seq_pos_max(llama_get_memory(b->ctx), seq) + 1;
    int oi = 0, rc = 0, done = 0;
    for (int c0 = 0; c0 < n; c0 += b->n_batch) {
        int m = n - c0 < b->n_batch ? n - c0 : b->n_batch;
        int oi0 = oi;
        b->batch.n_tokens = m;
        for (int i = 0; i < m; i++) {
            int g = c0 + i;
            b->batch.token[i] = toks[g]; b->batch.pos[i] = pos0 + g; b->batch.n_seq_id[i] = 1; b->batch.seq_id[i][0] = seq;
            int want = (oi < n_out && out_idx[oi] == g);
            b->batch.logits[i] = (int8_t) want; if (want) oi++;
        }
        int64_t ta = now_ns();
        rc = llama_decode(b->ctx, b->batch);
        llama_synchronize(b->ctx);
        td += now_ns() - ta;
        if (rc != 0) break;
        done += m;
        for (int j = oi0, r = 0; j < oi; j++, r++) {
            const float *l = llama_get_logits_ith(b->ctx, out_idx[j] - c0);
            if (!l) { rc = -101; break; }
            row_stats(l, b->n_vocab, end_tok, K, lse ? lse + j : NULL, p_end ? p_end + j : NULL,
                      top_ids ? top_ids + (size_t) j * K : NULL, top_l ? top_l + (size_t) j * K : NULL);
            if (rows) memcpy(rows + (size_t) j * b->n_vocab, l, sizeof(float) * (size_t) b->n_vocab);
        }
        if (rc) break;
    }
    if (oi != n_out && rc == 0) rc = -102;   /* out_idx sıralı değil ya da aralık dışı */
    if (t_ns) { t_ns[0] = now_ns() - t0; t_ns[1] = td; }
    if (n_done) *n_done = done;
    return rc;
}

/* ---- bellek */
static llama_memory_t mem(bs_t *b) { return llama_get_memory(b->ctx); }
void bs_seq_cp(bs_t *b, int src, int dst) { llama_memory_seq_cp(mem(b), src, dst, -1, -1); }
int bs_seq_rm(bs_t *b, int seq, int p0, int p1) { return llama_memory_seq_rm(mem(b), seq, p0, p1) ? 1 : 0; }
int bs_seq_pos_min(bs_t *b, int seq) { return (int) llama_memory_seq_pos_min(mem(b), seq); }
int bs_seq_pos_max(bs_t *b, int seq) { return (int) llama_memory_seq_pos_max(mem(b), seq); }
void bs_mem_clear(bs_t *b) { llama_memory_clear(mem(b), 1); }
size_t bs_state_seq_size(bs_t *b, int seq) { return llama_state_seq_get_size(b->ctx, seq); }

/* ---- örnekleyici */
void bs_sampler_reset(bs_t *b, uint32_t seed) {
    for (int i = 0; i < b->n_present; i++) b->present[b->present_list[i]] = 0;
    b->n_present = 0;
    if (seed != b->seed) { b->seed = seed; build_chains(b); }
    else { llama_sampler_reset(b->chain_off); llama_sampler_reset(b->chain_tail); }
}

/* S9 (23 Ara): araç çağrısı dilbilgisi. gbnf NULL/boş → kaldır. Her <tool_call>'da yeniden kurulur (durum sıfırdan; kök "root").
 * Dönüş 0, ayrıştırılamazsa -1. Ölçüm: report/mimari/arac/PLAN.md §2b (A8). */
int bs_grammar_set(bs_t *b, const char *gbnf, float temp, float top_p, float presence) {
    if (b->gram) { llama_sampler_free(b->gram); b->gram = NULL; }
    if (b->gram_tail) { llama_sampler_free(b->gram_tail); b->gram_tail = NULL; }
    if (b->gram_cnt) for (int i = 0; i < b->gram_nh && i < 64; i++) b->gram_cnt[b->gram_hist[i]] = 0;
    b->gram_nh = 0; b->gram_pres = presence;
    if (!gbnf || !gbnf[0]) return 0;
    if (presence != 0.0f && !b->gram_cnt) { b->gram_cnt = (uint16_t *) calloc((size_t) b->n_vocab, sizeof(uint16_t)); if (!b->gram_cnt) return -2; }
    b->gram = llama_sampler_init_grammar(b->vocab, gbnf, "root");
    if (!b->gram) return -1;
    struct llama_sampler_chain_params sp = llama_sampler_chain_default_params();
    sp.no_perf = 1;
    b->gram_tail = llama_sampler_chain_init(sp);
    llama_sampler_chain_add(b->gram_tail, llama_sampler_init_temp(temp));
    llama_sampler_chain_add(b->gram_tail, llama_sampler_init_top_p(top_p, 1));
    llama_sampler_chain_add(b->gram_tail, llama_sampler_init_dist(b->seed));
    return 0;
}

static void mark_present(bs_t *b, int32_t t) {
    if (t >= 0 && t < b->n_vocab && !b->present[t]) { b->present[t] = 1; b->present_list[b->n_present++] = t; }
}

/* mode 0 resmî zincir, 1 hızlı yol, 2 açgözlü, 3 araç çağrısı dilbilgisi (bs_grammar_set). row != NULL ise logit o satırdan (başka diziye decode'dan önce saklanmış),
 * değilse bağlamın idx. çıkışından (-1 son). Dönüş: token ya da <0 hata.
 * mode 0, llama_sampler_sample'ın yaptığının aynısı: bütün sözlükten cur_p kur, zinciri uygula, seçileni accept et. */
int32_t bs_sample(bs_t *b, int idx, int mode, const float *row) {
    const float *l = row ? row : llama_get_logits_ith(b->ctx, idx);
    if (!l) return -1;
    int32_t tok;
    if (mode == 0) {
        for (int i = 0; i < b->n_vocab; i++) { b->full[i].id = i; b->full[i].logit = l[i]; b->full[i].p = 0.0f; }
        llama_token_data_array arr = { b->full, (size_t) b->n_vocab, -1, false };
        llama_sampler_apply(b->chain_off, &arr);
        if (arr.selected < 0) return -2;
        tok = arr.data[arr.selected].id;
        llama_sampler_accept(b->chain_off, tok);
    } else if (mode == 3) {
        /* dilbilgisi: önce en yüksek top_k aday (cezasız) dilbilgisinden geçer; hiçbiri geçmezse bütün sözlük (llama.cpp ortak
         * örnekleyicisinin "önce örnekle, olmazsa dilbilgisiyle yeniden" yolunun karşılığı). */
        if (!b->gram) return -5;
        int K = b->top_k, k = 0; llama_token_data *c = b->cand;
        float gp = b->gram_cnt ? b->gram_pres : 0.0f;
        for (int i = 0; i < b->n_vocab; i++) {
            float v = l[i];
            if (gp != 0.0f && b->gram_cnt[i]) v -= gp;
            if (k == K && v <= c[K - 1].logit) continue;
            int j = k < K ? k++ : K - 1;
            while (j > 0 && c[j - 1].logit < v) { c[j] = c[j - 1]; j--; }
            c[j].id = i; c[j].logit = v; c[j].p = 0.0f;
        }
        llama_token_data_array arr = { c, (size_t) k, -1, false };
        llama_sampler_apply(b->gram, &arr);
        int ok = 0; for (size_t i = 0; i < arr.size; i++) if (arr.data[i].logit > -INFINITY) { ok = 1; break; }
        if (!ok) {
            for (int i = 0; i < b->n_vocab; i++) {
                b->full[i].id = i; b->full[i].logit = l[i] - ((gp != 0.0f && b->gram_cnt[i]) ? gp : 0.0f); b->full[i].p = 0.0f;
            }
            arr = (llama_token_data_array) { b->full, (size_t) b->n_vocab, -1, false };
            llama_sampler_apply(b->gram, &arr);
        }
        llama_sampler_apply(b->gram_tail, &arr);
        if (arr.selected < 0 || arr.data[arr.selected].logit == -INFINITY) return -2;
        tok = arr.data[arr.selected].id;
        llama_sampler_accept(b->gram, tok);
        llama_sampler_accept(b->gram_tail, tok);
        if (gp != 0.0f) {                            /* son 64 belirteç penceresi */
            int s = b->gram_nh % 64;
            if (b->gram_nh >= 64) b->gram_cnt[b->gram_hist[s]]--;
            b->gram_hist[s] = tok; b->gram_cnt[tok]++; b->gram_nh++;
        }
        return tok;                                  /* tekrar cezası listesine yazılmaz: gövde sohbet sözü değil */
    } else if (mode == 2) {
        int best = 0; for (int i = 1; i < b->n_vocab; i++) if (l[i] > l[best]) best = i;
        tok = best;
    } else {
        /* görülmüş token'lara presence cezası (resmî: logit -= 0*count + 1,5*(count>0); penalty_repeat 1 → değişmez) */
        int K = b->top_k, k = 0; llama_token_data *c = b->cand;
        float pen = b->presence;
        for (int i = 0; i < b->n_vocab; i++) {
            float v = l[i];
            if (b->present[i]) v = v - (0.0f + pen);
            if (k == K && v <= c[K - 1].logit) continue;
            int j = k < K ? k++ : K - 1;
            while (j > 0 && c[j - 1].logit < v) { c[j] = c[j - 1]; j--; }
            c[j].id = i; c[j].logit = v; c[j].p = 0.0f;
        }
        llama_token_data_array arr = { c, (size_t) k, -1, true };
        llama_sampler_apply(b->chain_tail, &arr);
        if (arr.selected < 0) return -2;
        tok = arr.data[arr.selected].id;
        llama_sampler_accept(b->chain_tail, tok);
    }
    mark_present(b, tok);
    return tok;
}

/* G3 kararı (18 Kas, kullanıcı "a"): ertelenmiş üretim adımı. bs_gen_step'in örnekleme yarısı: örnekle, EOG'u bildir, DECODE ETME.
 * Çağıran token'ı hemen yayımlar; decode'u bs_decode_one ile sonra (bir sonraki komuttan önce) yapar. Örnekleyici durumu bs_gen_step'le aynı
 * ilerler (aynı bs_sample çağrısı). t_ns[0] örnekleme. Dönüş: 0 (decode bekliyor), 1 EOG, <0 hata. */
int bs_gen_sample(bs_t *b, int mode, const float *row, int32_t *tok_out, int64_t *t_ns) {
    int64_t t0 = now_ns();
    int32_t tok = bs_sample(b, -1, mode, row);
    if (t_ns) t_ns[0] = now_ns() - t0;
    if (tok < 0) return -4;
    *tok_out = tok;
    return llama_vocab_is_eog(b->vocab, tok) ? 1 : 0;
}

/* Ertelenmiş token'ın decode'u: bs_gen_step'in decode yarısının birebir aynısı (tek token, konum = pos_max + 1, logit açık). t_ns[0] decode. */
int bs_decode_one(bs_t *b, int seq, int32_t tok, int64_t *t_ns) {
    int64_t t0 = now_ns();
    int pos = (int) llama_memory_seq_pos_max(mem(b), seq) + 1;
    b->batch.n_tokens = 1; b->batch.token[0] = tok; b->batch.pos[0] = pos; b->batch.n_seq_id[0] = 1;
    b->batch.seq_id[0][0] = seq; b->batch.logits[0] = 1;
    int rc = llama_decode(b->ctx, b->batch);
    llama_synchronize(b->ctx);
    if (t_ns) t_ns[0] = now_ns() - t0;
    return rc == 0 ? 0 : (rc > 0 ? -1000 - rc : -2000 + rc);
}

/* Bir üretim adımı: son logitten örnekle; EOG değilse token'ı seq'e yaz (tek token, logit açık).
 * p_end: örneklemeden önce ham logitte P(end_tok). t_ns: [0] örnekleme, [1] decode. Dönüş: 0 devam, 1 EOG, <0 hata. */
int bs_gen_step(bs_t *b, int seq, int mode, int32_t end_tok, const float *row, int32_t *tok_out, float *p_end, int64_t *t_ns) {
    int64_t t0 = now_ns();
    if (p_end) {
        const float *l = row ? row : llama_get_logits_ith(b->ctx, -1);
        if (!l) return -3;
        row_stats(l, b->n_vocab, end_tok, 0, NULL, p_end, NULL, NULL);
    }
    int32_t tok = bs_sample(b, -1, mode, row);
    int64_t t1 = now_ns();
    if (tok < 0) return -4;
    *tok_out = tok;
    if (llama_vocab_is_eog(b->vocab, tok)) { if (t_ns) { t_ns[0] = t1 - t0; t_ns[1] = 0; } return 1; }
    int pos = (int) llama_memory_seq_pos_max(mem(b), seq) + 1;
    b->batch.n_tokens = 1; b->batch.token[0] = tok; b->batch.pos[0] = pos; b->batch.n_seq_id[0] = 1;
    b->batch.seq_id[0][0] = seq; b->batch.logits[0] = 1;
    int rc = llama_decode(b->ctx, b->batch);
    llama_synchronize(b->ctx);
    if (t_ns) { t_ns[0] = t1 - t0; t_ns[1] = now_ns() - t1; }
    return rc == 0 ? 0 : (rc > 0 ? -1000 - rc : -2000 + rc);
}
