// Preizkusni odjemalec za evdi (virtualni monitor): doda napravo, se poveze z EDID, bere posodobitve slike: argv[2] = sekunde (privzeto 8), 0 = do SIGTERM (cisti odklop).
// Prevod: cc -I../module -I<libdrm> evdi-odjemalec.c -L<library> -levdi -o evdi-odjemalec
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <signal.h>
#include <poll.h>
#include <evdi_lib.h>

static volatile sig_atomic_t konec = 0;
static void ustavi(int sig) { (void)sig; konec = 1; }
static int posodobitev = 0, w = 0, h = 0;
static unsigned char *medpomnilnik = NULL;
static struct evdi_buffer buf;
static evdi_handle card;

static void crpaj(void) {
    // prevzemi vse pripravljene slicice; ko request_update vrne false, caka na dogodek update_ready
    while (evdi_request_update(card, 0)) { int n = 16; evdi_grab_pixels(card, buf.rects, &n); posodobitev++; }
}
static void nacin(struct evdi_mode m, void *u) {
    (void)u;
    w = m.width; h = m.height;
    if (medpomnilnik) { evdi_unregister_buffer(card, 0); free(medpomnilnik); free(buf.rects); }
    medpomnilnik = calloc((size_t)w * h, 4);
    buf.id = 0; buf.buffer = medpomnilnik; buf.width = w; buf.height = h; buf.stride = w * 4;
    buf.rects = calloc(16, sizeof(struct evdi_rect)); buf.rect_count = 16;
    evdi_register_buffer(card, buf);
    printf("nacin %dx%d\n", w, h); fflush(stdout);
    crpaj();
}
static void pripravljeno(int id, void *u) {
    (void)u; (void)id;
    int n = 16;
    evdi_grab_pixels(card, buf.rects, &n);
    posodobitev++;
    crpaj();
}
static void nic(void *u) { (void)u; }

int main(int argc, char **argv) {
    int naprava = -1;
    for (int i = 0; i < 8; i++) if (evdi_check_device(i) == AVAILABLE) { naprava = i; break; }
    if (naprava < 0) { printf("ni proste naprave evdi (kartica ni dodana)\n"); return 2; }
    card = evdi_open(naprava);
    if (!card || card == EVDI_INVALID_HANDLE) { printf("evdi_open ni uspel\n"); return 3; }
    unsigned char edid[128];
    FILE *f = fopen(argc > 1 ? argv[1] : "edid.bin", "rb");
    if (!f || fread(edid, 1, 128, f) != 128) { printf("ni EDID\n"); return 4; }
    fclose(f);
    evdi_connect(card, edid, 128, 1920 * 1080);
    struct evdi_event_context ctx;
    memset(&ctx, 0, sizeof ctx);
    ctx.mode_changed_handler = nacin;
    ctx.update_ready_handler = pripravljeno;
    ctx.dpms_handler = (void (*)(int, void *))nic;
    ctx.crtc_state_handler = (void (*)(int, void *))nic;
    int fd = evdi_get_event_ready(card);
    int trajanje = argc > 2 ? atoi(argv[2]) : 8;
    signal(SIGTERM, ustavi); signal(SIGINT, ustavi);
    time_t zac = time(NULL);
    while (!konec && (trajanje == 0 || time(NULL) - zac < trajanje)) {
        struct pollfd p = { .fd = fd, .events = POLLIN };
        if (poll(&p, 1, 200) > 0) evdi_handle_events(card, &ctx);
        { static time_t t0 = 0; time_t t = time(NULL); if (t != t0) { t0 = t; fprintf(stderr, "posodobitev=%d\n", posodobitev); } }
    }
    printf("naprava=%d posodobitev=%d\n", naprava, posodobitev);
    evdi_disconnect(card);
    evdi_close(card);
    return 0;
}
