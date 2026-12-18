// Exercise the actual parser/resolver/save path with isolated configuration files.
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "settings.h"

bool bind_settings_load(const char *key, const char *val) { (void)key; (void)val; return false; }
void bind_settings_save(FILE *file) { (void)file; }

// A temporal mode keeps a history and needs its SDK's runtime: never a default (settings_resolve_defaults)
static bool temporal_mode(int m) { return m == UPSCALE_FSR_TEMPORAL || m == UPSCALE_DLSS || m == UPSCALE_DLAA; }
// The mode a larecomp.ini word loads as here (metalfx / fsr1 name the other OS's upscaler: this OS's sharp one)
static int word_mode(const char *word) {
    static const struct { const char *word; int mode; } t[] = {
        {"bilinear", UPSCALE_BILINEAR}, {"metalfx", UPSCALE_METALFX}, {"fsr1", UPSCALE_FSR1},
        {"fsr-temporal", UPSCALE_FSR_TEMPORAL}, {"dlss", UPSCALE_DLSS}, {"dlaa", UPSCALE_DLAA},
        {"native", UPSCALE_NATIVE}};
    for (size_t i = 0; i < sizeof t / sizeof *t; i++)
        if (!strcmp(word, t[i].word)) {
#if defined(__APPLE__)
            return t[i].mode == UPSCALE_FSR1 ? UPSCALE_METALFX : t[i].mode;
#else
            return t[i].mode == UPSCALE_METALFX ? UPSCALE_FSR1 : t[i].mode;
#endif
        }
    return -1;
}

int main(int argc, char **argv) {
    if (argc >= 2 && !strcmp(argv[1], "run-settings")) {  // LARECOMP_SET (--set): applied, never saved over the file's
        settings_load();                                     // values unless changed in the menu ("change": volume)
        if (argc == 3 && !strcmp(argv[2], "change")) g_settings.volume = 0.25f;
        g_settings.reverb = !g_settings.reverb;  // (another setting changed in the menu: saved as usual)
        settings_save();
        settings_save();  // (twice: the file's own lines stay for every save)
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "upscaler-auto")) {  // "upscaler = auto" / no upscaler line: the GPU's default
        settings_load();
        assert(g_settings.upscaler_auto);
        settings_resolve_defaults(true);
        assert(g_settings.upscaler == UPSCALE_BILINEAR && g_default_upscaler == UPSCALE_BILINEAR);
        settings_resolve_defaults(false);
        assert(g_settings.upscaler == UPSCALE_SHARP);
        settings_save();  // (still "auto")
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "res-auto")) {  // "resolution = auto" / none: Match display on every GPU (Dynamic is no default yet)
        settings_load();
        assert(g_settings.res_auto);
        settings_resolve_defaults(true);
        assert(g_settings.res_mode == RES_MATCH && g_default_res_mode == RES_MATCH && g_gpu_integrated);
        settings_resolve_defaults(false);
        assert(g_settings.res_mode == RES_MATCH && !g_gpu_integrated);
        settings_save();  // (still "auto")
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "res-chosen")) {  // a saved resolution is kept on an integrated GPU
        settings_load();
        assert(!g_settings.res_auto);
        int mode = g_settings.res_mode;
        settings_resolve_defaults(true);
        assert(g_settings.res_mode == mode);
        settings_save();
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "upscaler-chosen")) {  // a choice is kept on an integrated GPU
        settings_load();
        assert(!g_settings.upscaler_auto);
        settings_resolve_defaults(true);
        assert(g_settings.upscaler == UPSCALE_SHARP);
        return 0;
    }
    if (argc == 3 && !strcmp(argv[1], "upscaler-word")) {  // a word loads as its mode (the file's own word is what
        settings_load();                                    // settings_save writes back: tools/test_settings.py checks it)
        int mode = word_mode(argv[2]);
        assert(mode >= 0);
        assert(!g_settings.upscaler_auto);
        assert(g_settings.upscaler == mode);
        settings_save();
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "upscaler-unknown")) {  // an unknown word: auto, as no line would be
        settings_load();
        assert(g_settings.upscaler_auto);
        settings_save();
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "upscaler-env")) {  // LARECOMP_UPSCALER over a saved choice, and over auto
        settings_load();
        assert(!g_settings.upscaler_auto);
        assert(g_settings.upscaler == word_mode(getenv("LARECOMP_UPSCALER")));
        settings_save();  // (the file keeps its own word: the override is for this run)
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "upscaler-env-auto")) {  // LARECOMP_UPSCALER=auto over a saved choice
        settings_load();
        assert(g_settings.upscaler_auto);
        settings_save();
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "upscaler-choose")) {  // the menu's choice ends LARECOMP_UPSCALER, and is saved
        settings_load();
        assert(g_settings.upscaler == word_mode(getenv("LARECOMP_UPSCALER")));  // (the override is what runs)
        settings_choose_upscaler(UPSCALE_BILINEAR);
        assert(!g_settings.upscaler_auto && g_settings.upscaler == UPSCALE_BILINEAR);
        settings_save();
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "upscaler-status")) {  // settings_set_upscaler_status: what the menu shows
        assert(!settings_upscaler_status_active()[0] && !settings_upscaler_status_reason()[0]);
        settings_set_upscaler_status("fsr1", "sdk-missing");
        assert(!strcmp(settings_upscaler_status_active(), "fsr1"));
        assert(!strcmp(settings_upscaler_status_reason(), "sdk-missing"));
        settings_set_upscaler_status(NULL, NULL);  // (nothing known again: the menu shows nothing)
        assert(!settings_upscaler_status_active()[0] && !settings_upscaler_status_reason()[0]);
        settings_set_upscaler_status("dlss", "");
        assert(!strcmp(settings_upscaler_status_active(), "dlss") && !settings_upscaler_status_reason()[0]);
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "defaults-not-temporal")) {  // auto never resolves to a temporal mode
        settings_load();
        assert(g_settings.upscaler_auto);
        settings_resolve_defaults(true);
        assert(!temporal_mode(g_settings.upscaler) && !temporal_mode(g_default_upscaler));
        settings_resolve_defaults(false);
        assert(!temporal_mode(g_settings.upscaler) && !temporal_mode(g_default_upscaler));
        settings_save();  // (still "auto")
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "colours")) {  // Cosmetics colour rows: palette names, #RRGGBB, older names
        settings_load();
        assert(g_settings.tunic.pick == 3);                                          // Yellow (older tunic) -> Gold
        assert(g_settings.hearts.pick == 9);                                         // Pink
        assert(g_settings.hair.pick == COL_CUSTOM && g_settings.hair.rgb == 0x12AB34);
        assert(g_settings.shield.pick == COL_DEFAULT);                               // unknown -> Default
        assert(g_settings.skin.pick == COL_RANDOM);
        assert(g_settings.grass.pick == COL_GRAY && g_settings.walls.pick == COL_GRAY);  // (no Black there)
        assert(g_settings.sand.pick == COL_BLACK);
        for (unsigned r = 0; r < 64; r++) {  // Random: never a colour the row leaves out
            assert(col_random_pick(COL_SLOT_GRASS, r) != COL_BLACK && col_random_pick(COL_SLOT_WALLS, r) != COL_BLACK);
            int p = col_random_pick(COL_SLOT_GRASS, r);
            assert(p > COL_DEFAULT && p < COL_RANDOM);
        }
        settings_save();
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "old-keys")) {  // a file with LA's randomizer keys: loads, the rest kept
        settings_load();
        assert(g_settings.aspect == ASPECT_ORIGINAL);
        assert(!strcmp(g_settings.rando_seed, "X"));
        settings_save();
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "eow-defaults")) {  // a file with no DLSS row: off
        settings_load();
        assert(!g_settings.dlss_experimental);
        settings_save();
        return 0;
    }
    if (argc == 3 && !strcmp(argv[1], "dlss")) {  // the DLSS toggle: the whole value is 1, or it is off
        settings_load();
        // (a number, as the parser reads one: digits only with the spaces around it allowed, leading zeros kept)
        const char *v = argv[2], *e = v + strlen(v);
        while (*v == ' ' || *v == '\t') v++;
        while (e > v && (e[-1] == ' ' || e[-1] == '\t')) e--;
        bool digits = e > v;
        int n = 0;
        for (const char *p = v; p < e; p++) {
            if (*p < '0' || *p > '9') digits = false;
            else if (n < 100000) n = n * 10 + (*p - '0');
        }
        assert(g_settings.dlss_experimental == (digits && n == 1));
        settings_save();
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "lang-host")) {  // LANG_AUTO's code on this machine (the menus' language)
        printf("%s\n", settings_language());
        return 0;
    }
    assert(argc == 3);
    settings_load();
    assert(!g_settings.upscaler_auto);
    assert(!strcmp(settings_language(), argv[1]));
    assert(!strcmp(g_settings.rando_seed, argv[2]));
    assert(g_settings.aspect == ASPECT_ORIGINAL);
    assert(g_settings.upscaler == UPSCALE_BILINEAR);
    assert(g_settings.prompts == PROMPTS_XBOX);
    assert(g_settings.volume == 1.25f);
    settings_save();
    return 0;
}
