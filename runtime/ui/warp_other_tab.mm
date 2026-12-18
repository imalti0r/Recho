// Warp tab for Echoes of Wisdom, laid out and driven as LAS Recomp's (warp_tab.mm): two columns as the other tabs. On
// the left a list - Overworld, Towns & houses, Dungeons, Small dungeons, Still World, Challenges - with each section's
// areas A-Z, opening like folders onto their places; on the right a map of the place under the cursor. The places are
// the arrival points in the game's own level files, read at first use (runtime/hle/warp_other.c warp_other_places),
// so nothing of the game is kept here: an area's name is made from its level's name ("GerudoHouse001" -> "Gerudo
// House 1"), the overworld's areas from its arrival points' ("F_HyruleLake_Warp_001" -> Hyrule lake), and the maps are
// drawn from where the level's actors stand (warp_other_level_points): the whole overworld with the area's points lit,
// or a level's floor of rooms with a closer look at the room. Picking a place queues the jump (warp_other_request).
#include <ctype.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <algorithm>
#include <map>
#include <set>
#include <string>
#include <vector>

#include "../platform.h"  // (PLAT_TOUCH)
#include "i18n.h"
#include "imgui.h"
#include "plastic.h"
#include "option_rows.h"
#include "osk.h"

extern "C" {
#include "../hle.h"
int warp_other_places(const void **out);
const char *warp_other_place_level(int i);
const char *warp_other_place_locator(int i);
bool warp_other_place_pos(int i, float *x, float *y, float *z, int *room);
typedef struct { float x, y, z; int room; } WarpOtherPt;
int warp_other_level_points(const char *level, const WarpOtherPt **out);
const char *warp_other_current_level(void);
int warp_other_in_play(void);
void warp_other_request(const char *level, const char *locator);
}

// ---------- names (made from the game's own level and arrival point names) ----------
// "GerudoHouse001" -> "Gerudo House 1", "SnowyMountain" -> "Snowy Mountain" (words split, numbers without their zeros)
static std::string words(const std::string &s) {
    std::string o;
    for (size_t i = 0; i < s.size(); i++) {
        char c = s[i], p = i ? s[i - 1] : 0;
        if (c == '_') { if (!o.empty() && o.back() != ' ') o += ' '; continue; }
        bool brk = i && ((isupper((unsigned char)c) && (islower((unsigned char)p) || isdigit((unsigned char)p))) ||
                         (isdigit((unsigned char)c) && isalpha((unsigned char)p)));
        if (brk && !o.empty() && o.back() != ' ') o += ' ';
        bool num_start = o.empty() || o.back() == ' ';
        if (c == '0' && num_start && i + 1 < s.size() && isdigit((unsigned char)s[i + 1])) continue;  // (leading zeros)
        o += c;
    }
    while (!o.empty() && o.back() == ' ') o.pop_back();
    for (auto &r : {std::make_pair("SDungeon", "Small dungeon"), std::make_pair("LDungeon", "Dungeon")})  // ("SDungeon053House")
        for (size_t at; (at = o.find(r.first)) != std::string::npos;) o.replace(at, strlen(r.first), r.second);
    return o;
}
static int number_in(const char *s) {  // "L_Dungeon004" -> 4 (-1: none)
    const char *p = s + strlen(s);
    while (p > s && isdigit((unsigned char)p[-1])) p--;
    return isdigit((unsigned char)*p) ? atoi(p) : -1;
}
// The overworld area of one of its arrival points: "F_HyruleLake_Warp_001", "Field_SnowyMountainWarp002",
// "Coast002_001", "Wildernesst004_003" -> HyruleLake, SnowyMountain, Coast, Wilderness
static std::string field_region(const char *loc) {
    const char *p = loc;
    if (!strncmp(p, "F_", 2)) p += 2;
    else if (!strncmp(p, "Field_", 6)) p += 6;
    std::string r;
    while (*p && isalpha((unsigned char)*p)) r += *p++;
    for (const char *tail : {"Warp", "FB"})
        if (r.size() > strlen(tail) && !r.compare(r.size() - strlen(tail), std::string::npos, tail)) r.erase(r.size() - strlen(tail));
    if (r == "Wildernesst") r = "Wilderness";  // (the level files' own spelling)
    return r;
}

enum { SEC_OW, SEC_TOWN, SEC_DG, SEC_SD, SEC_SW, SEC_CH, SEC_N };
static const char *const kSecName[] = {"Overworld", "Towns & houses", "Dungeons", "Small dungeons", "Still World", "Challenges"};

static int section_of(const char *lv) {
    if (!strcmp(lv, "Field")) return SEC_OW;
    if (!strncmp(lv, "L_Dungeon", 9)) return SEC_DG;
    if (!strncmp(lv, "S_Dungeon", 9)) return SEC_SD;
    if (!strncmp(lv, "FieldBoundary", 13) || !strncmp(lv, "BS_Dungeon", 10)) return SEC_SW;
    if (!strncmp(lv, "BC_", 3) || !strcmp(lv, "BattleChallengeRoom")) return SEC_CH;
    return SEC_TOWN;
}
static std::string area_name(const char *lv) {
    int n = number_in(lv);
    char b[96];
    if (!strncmp(lv, "L_Dungeon", 9)) {
        if (n > 0) return snprintf(b, sizeof b, "Dungeon %d", n), b;
        return !strcmp(lv + 9, "Last") ? "Final dungeon" : words(lv + 9) + " dungeon";
    }
    if (!strncmp(lv, "S_Dungeon", 9) && n > 0) return snprintf(b, sizeof b, "Small dungeon %d", n), b;
    if (!strncmp(lv, "BS_Dungeon", 10) && n > 0) return snprintf(b, sizeof b, "Still World dungeon %d", n), b;
    if (!strncmp(lv, "FieldBoundary", 13)) {
        std::string rest = lv + 13;  // "004_002", "Castle", "Last"
        int a, b2;
        if (sscanf(rest.c_str(), "%d_%d", &a, &b2) == 2) return snprintf(b, sizeof b, "Still World %d, part %d", a, b2), b;
        if (!rest.empty() && isdigit((unsigned char)rest[0])) return "Still World " + words(rest);
        return "Still World: " + words(rest);
    }
    if (!strncmp(lv, "BC_Boss", 7)) return "Boss challenge: " + words(lv + 7);
    if (!strncmp(lv, "BC_", 3) && n > 0) return snprintf(b, sizeof b, "Challenge %d", n), b;
    return words(lv);
}
static const char *compass(float fy, float fx) {  // (0-1 across the area)
    static const char *const k[3][3] = {{"north-west", "north", "north-east"}, {"west", "middle", "east"}, {"south-west", "south", "south-east"}};
    int v = fy < 1 / 3.0f ? 0 : fy > 2 / 3.0f ? 2 : 1, h = fx < 1 / 3.0f ? 0 : fx > 2 / 3.0f ? 2 : 1;
    return k[v][h];
}
// What kind of arrival point a name says it is: "L004_R011_LadderN" -> ladder, north
static std::string point_kind(const char *loc) {
    struct { const char *key, *what; } kinds[] = {{"Ladder", "ladder"}, {"Stair", "stairs"}, {"Warp", "waypoint"}, {"warp", "waypoint"},
                                                {"Start", "start"}, {"Entrance", "entrance"}, {"Escape", "exit"}, {"Goal", "goal"}};
    for (auto &k : kinds) {
        const char *p = strstr(loc, k.key);
        if (!p) continue;
        std::string w = k.what;
        p += strlen(k.key);
        if ((*p == 'N' || *p == 'S' || *p == 'E' || *p == 'W') && (!p[1] || p[1] == '_'))
            w += *p == 'N' ? ", north" : *p == 'S' ? ", south" : *p == 'E' ? ", east" : ", west";
        return w;
    }
    return "arrival point";
}

// ---------- places ----------
struct Entry {
    int place;              // warp_other_places index
    std::string name, sub;  // English (shown through L_line)
    std::string desc;
    std::string id;         // "<level>/<locator>"
    int room = -1;          // (its room in the level)
    bool pos = false;
    float x = 0, y = 0, z = 0;
};
struct Area {
    int sec;
    std::string name;  // English
    std::string level;
    std::vector<Entry> entries;
};
static std::vector<Area> g_areas;

static bool nat_less(const std::string &a, const std::string &b) {  // "Dungeon 2" before "Dungeon 10"
    size_t i = 0, j = 0;
    while (i < a.size() && j < b.size()) {
        if (isdigit((unsigned char)a[i]) && isdigit((unsigned char)b[j])) {
            long x = strtol(a.c_str() + i, NULL, 10), y = strtol(b.c_str() + j, NULL, 10);
            if (x != y) return x < y;
            while (i < a.size() && isdigit((unsigned char)a[i])) i++;
            while (j < b.size() && isdigit((unsigned char)b[j])) j++;
            continue;
        }
        if (a[i] != b[j]) return tolower((unsigned char)a[i]) < tolower((unsigned char)b[j]);
        i++, j++;
    }
    return a.size() - i < b.size() - j;
}

static void build_places(void) {
    int n = warp_other_places(nullptr);
    std::map<std::string, int> area_of;  // "<sec>|<name>"
    for (int i = 0; i < n; i++) {
        const char *lv = warp_other_place_level(i), *loc = warp_other_place_locator(i);
        int sec = section_of(lv);
        std::string an = sec == SEC_OW ? words(field_region(loc)) : area_name(lv);
        if (an.empty()) an = "Other";
        std::string k = std::to_string(sec) + "|" + an;
        if (!area_of.count(k)) {
            area_of[k] = (int)g_areas.size();
            Area a;
            a.sec = sec, a.name = an, a.level = lv;
            g_areas.push_back(a);
        }
        Entry e;
        e.place = i, e.id = std::string(lv) + "/" + loc;
        e.pos = warp_other_place_pos(i, &e.x, &e.y, &e.z, &e.room);
        g_areas[area_of[k]].entries.push_back(e);
    }
    for (auto &a : g_areas) {
        // the area's spread (for the overworld's "north-west" and the like)
        float x0 = 1e30f, x1 = -1e30f, z0 = 1e30f, z1 = -1e30f;
        std::set<int> rooms;
        for (auto &e : a.entries)
            if (e.pos) x0 = std::min(x0, e.x), x1 = std::max(x1, e.x), z0 = std::min(z0, e.z), z1 = std::max(z1, e.z), rooms.insert(e.room);
        for (auto &e : a.entries) {
            const char *loc = warp_other_place_locator(e.place);
            if (a.sec == SEC_OW) {
                bool wp = strstr(loc, "Warp") || strstr(loc, "warp");
                e.name = wp ? "Waypoint" : "Spot";
                if (e.pos && a.entries.size() > 1 && x1 > x0 && z1 > z0) e.name += std::string(", ") + compass((e.z - z0) / (z1 - z0), (e.x - x0) / (x1 - x0));
                e.sub = wp ? "Waypoint" : "Out in the open";
            } else {
                // the room: from the name ("L001_R006_LadderW": room 6), else the level's own room number
                int r = -1;
                for (const char *p = strstr(loc, "_R"); p && r < 0; p = strstr(p + 1, "_R"))
                    if (isdigit((unsigned char)p[2])) r = atoi(p + 2);
                if (r < 0 && rooms.size() > 1 && e.room >= 0) r = e.room + 1;
                std::string k = point_kind(loc);
                if (r >= 0) {
                    e.name = "Room " + std::to_string(r) + ": " + k;
                } else if (a.entries.size() == 1) {
                    e.name = a.sec == SEC_TOWN ? "Inside" : "Start";
                } else {
                    e.name = k;
                    e.name[0] = (char)toupper((unsigned char)e.name[0]);
                }
                e.sub = r >= 0 ? "Room " + std::to_string(r) : a.sec == SEC_TOWN ? "Inside" : "Arrival point";
            }
        }
        // the same name twice in an area: a number
        std::map<std::string, int> count, seen;
        for (auto &e : a.entries) count[e.name]++;
        for (auto &e : a.entries)
            if (count[e.name] > 1) e.name += " " + std::to_string(++seen[e.name]);
        for (auto &e : a.entries) e.desc = std::string(L_line(a.name)) + ". " + L_line(e.sub) + ".";
        std::sort(a.entries.begin(), a.entries.end(), [](const Entry &x, const Entry &y) { return nat_less(x.name, y.name); });
    }
    std::sort(g_areas.begin(), g_areas.end(), [](const Area &x, const Area &y) { return x.sec != y.sec ? x.sec < y.sec : nat_less(x.name, y.name); });
}

// ---------- maps: where the level's actors stand, as dots ----------
struct RoomBox { float x0 = 1e30f, x1 = -1e30f, y0 = 1e30f, y1 = -1e30f, z0 = 1e30f, z1 = -1e30f; int n = 0; bool side = false; };
struct Geo {
    std::map<int, RoomBox> rooms;
    const WarpOtherPt *pts = nullptr;
    int npts = 0;
};
static const Geo &geo_of(const std::string &level) {
    static std::map<std::string, Geo> cache;
    auto it = cache.find(level);
    if (it != cache.end()) return it->second;
    Geo &g = cache[level];
    g.npts = warp_other_level_points(level.c_str(), &g.pts);
    for (int i = 0; i < g.npts; i++) {
        const WarpOtherPt &p = g.pts[i];
        RoomBox &b = g.rooms[p.room];
        b.x0 = std::min(b.x0, p.x), b.x1 = std::max(b.x1, p.x), b.y0 = std::min(b.y0, p.y), b.y1 = std::max(b.y1, p.y);
        b.z0 = std::min(b.z0, p.z), b.z1 = std::max(b.z1, p.z), b.n++;
    }
    // a room seen from the side (the 2D passages): everything on one depth, spread up and down
    for (auto &r : g.rooms) r.second.side = r.second.z1 - r.second.z0 < 2.5f && r.second.y1 - r.second.y0 > 3;
    return g;
}
// A view: world (u = x, v = z from above or -y from the side) to the box, keeping the shape
struct View {
    bool side;
    float u0, v0, s, ox, oy;
    ImVec2 at(float x, float y, float z) const { return ImVec2(ox + (x - u0) * s, oy + ((side ? -y : z) - v0) * s); }
};
static View view_for(ImVec2 a, ImVec2 b, bool side, float u0, float u1, float v0, float v1) {
    float pad = 10, w = std::max(1.0f, u1 - u0), h = std::max(1.0f, v1 - v0);
    float s = std::min((b.x - a.x - 2 * pad) / w, (b.y - a.y - 2 * pad) / h);
    View v{side, u0, v0, s, 0, 0};
    v.ox = (a.x + b.x) / 2 - w * s / 2, v.oy = (a.y + b.y) / 2 - h * s / 2;
    return v;
}
// The actors as land: a grid with a cell set where any actor stands, grown so a sparse level still reads as
// one shape, filled and outlined. a, b: the box drawn in
static void draw_shape(ImDrawList *dl, const View &v, ImVec2 a, ImVec2 b, const Geo &g, int room, bool top_only, ImU32 col, ImU32 edge) {
    float cell = std::max(3.0f, std::min(b.x - a.x, b.y - a.y) / 64);
    int w = (int)((b.x - a.x) / cell) + 1, h = (int)((b.y - a.y) / cell) + 1;
    if (w <= 0 || h <= 0) return;
    static std::vector<char> hit, land;
    hit.assign((size_t)w * h, 0);
    int n = 0;
    for (int i = 0; i < g.npts; i++) {
        const WarpOtherPt &p = g.pts[i];
        if (room >= 0 && p.room != room) continue;
        if (top_only) { auto r = g.rooms.find(p.room); if (r != g.rooms.end() && r->second.side) continue; }
        ImVec2 q = v.at(p.x, p.y, p.z);
        int cx = (int)((q.x - a.x) / cell), cy = (int)((q.y - a.y) / cell);
        if (cx < 0 || cy < 0 || cx >= w || cy >= h || hit[(size_t)cy * w + cx]) continue;
        hit[(size_t)cy * w + cx] = 1, n++;
    }
    if (!n) return;
    // grow each cell by about half the mean gap between them (the overworld: 1, a room of a few actors: up to 4)
    int lo_x = w, hi_x = 0, lo_y = h, hi_y = 0;
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++)
            if (hit[(size_t)y * w + x]) lo_x = std::min(lo_x, x), hi_x = std::max(hi_x, x), lo_y = std::min(lo_y, y), hi_y = std::max(hi_y, y);
    float spread = (float)(hi_x - lo_x + 1) * (hi_y - lo_y + 1);
    int grow = std::max(1, std::min(4, (int)(0.5f * sqrtf(spread / n) + 0.5f)));
    land.assign((size_t)w * h, 0);
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++) {
            if (!hit[(size_t)y * w + x]) continue;
            for (int dy = -grow; dy <= grow; dy++)
                for (int dx = -grow; dx <= grow; dx++) {
                    int xx = x + dx, yy = y + dy;
                    if (dx * dx + dy * dy <= grow * grow && xx >= 0 && yy >= 0 && xx < w && yy < h) land[(size_t)yy * w + xx] = 1;
                }
        }
    auto at = [&](int x, int y) { return x >= 0 && y >= 0 && x < w && y < h && land[(size_t)y * w + x]; };
    for (int y = 0; y < h; y++) {  // (runs of cells as one rect: fewer draws, no seams)
        for (int x = 0; x < w;) {
            if (!at(x, y)) { x++; continue; }
            int x0 = x;
            while (at(x, y)) x++;
            dl->AddRectFilled(ImVec2(a.x + x0 * cell, a.y + y * cell), ImVec2(a.x + x * cell, a.y + (y + 1) * cell), col);
        }
    }
    for (int y = 0; y < h; y++)  // the coast
        for (int x = 0; x < w; x++) {
            if (!at(x, y)) continue;
            float x0 = a.x + x * cell, y0 = a.y + y * cell, x1 = x0 + cell, y1 = y0 + cell;
            if (!at(x - 1, y)) dl->AddLine(ImVec2(x0, y0), ImVec2(x0, y1), edge, 1.5f);
            if (!at(x + 1, y)) dl->AddLine(ImVec2(x1, y0), ImVec2(x1, y1), edge, 1.5f);
            if (!at(x, y - 1)) dl->AddLine(ImVec2(x0, y0), ImVec2(x1, y0), edge, 1.5f);
            if (!at(x, y + 1)) dl->AddLine(ImVec2(x0, y1), ImVec2(x1, y1), edge, 1.5f);
        }
}
static void draw_dot(ImDrawList *dl, ImVec2 c, bool hot, bool lit) {
    float r = hot ? 7 : lit ? 5 : 3;
    if (hot) {
        float t = (float)ImGui::GetTime();
        dl->AddCircle(c, r + 4 + 2 * sinf(t * 4), IM_COL32(240, 196, 90, 200), 0, 2);
    }
    dl->AddCircleFilled(c, r, hot ? IM_COL32(255, 214, 102, 255) : lit ? IM_COL32(244, 190, 72, 255) : IM_COL32(214, 222, 232, 160));
    if (hot || lit) dl->AddCircle(c, r, IM_COL32(16, 14, 20, 255), 0, 1.5f);
}

// ---------- the tab ----------
static char g_filter[64];
static std::set<std::string> g_open;  // open sections ("S<n>") and areas ("A<n>|<name>")
static std::string g_show;            // the row the map shows: an entry id, or an area key
static int g_show_area = -1;
static std::string g_focus_prev, g_focus_now, g_focus_req;
static int g_last_frame = -10;
static bool g_back_took, g_close_pressed;
extern "C" bool warp_other_tab_took_back(void) { return g_back_took; }
extern "C" bool warp_other_tab_close_pressed(void) { bool r = g_close_pressed; g_close_pressed = false; return r; }

static std::string area_key(const Area &a) { return "A" + std::to_string(a.sec) + "|" + a.name; }
static bool area_here(const Area &a, const char *cur) {
    if (!*cur || a.level != cur) return false;
    return a.sec != SEC_OW;  // (the overworld: not known which of its areas)
}
static bool matches(const Area &a, const Entry &e, const char *f) {
    std::string fields[] = {e.name, e.sub, a.name, L_line(e.name), L_line(a.name)};
    std::string y = f;
    std::transform(y.begin(), y.end(), y.begin(), ::tolower);
    for (auto &s : fields) {
        std::string x = s;
        std::transform(x.begin(), x.end(), x.begin(), ::tolower);
        if (x.find(y) != std::string::npos) return true;
    }
    return false;
}
static bool pressed_right(void) {
    return ImGui::IsKeyPressed(ImGuiKey_GamepadDpadRight) || ImGui::IsKeyPressed(ImGuiKey_GamepadLStickRight) || ImGui::IsKeyPressed(ImGuiKey_RightArrow);
}
static void row_focus(const std::string &key, const std::string &show, int area) {
    if (g_focus_req == key) g_focus_req.clear(), opt_focus_item();
    bool foc = opt_item_nav_focused();
    if (foc) g_focus_now = key;
    if (foc || ImGui::IsItemHovered()) g_show = show, g_show_area = area;
}
static bool header(const std::string &key, const char *label, const char *value, bool open, const std::string &show, int area) {
    ImGui::PushID(key.c_str());
    if (open) opt_mark_next();
    opt_shown_next();
    bool hit = opt_link(label, NULL, value);
    ImGui::PopID();
    row_focus(key, show, area);
    if (!hit) return false;
    if (open && pressed_right()) return false;  // (Right opens; it never closes)
    if (open) g_open.erase(key);
    else g_open.insert(key);
    g_focus_req = key;
    return true;
}
static void do_warp(const Area &a, const Entry &e) {
    warp_other_request(warp_other_place_level(e.place), warp_other_place_locator(e.place));
    LOG("[warp] menu: %s / %s (%s %s)\n", a.name.c_str(), e.name.c_str(), warp_other_place_level(e.place), warp_other_place_locator(e.place));
}
static bool entry_row(const Area &a, int ai, const Entry &e, bool enabled) {
    std::string key = "E" + e.id;
    ImGui::PushID(key.c_str());
    if (!enabled) opt_disable_next();
    opt_shown_next();
    bool go = opt_action(L_line(e.name).c_str(), "", e.desc.c_str(), false);
    ImGui::PopID();
    row_focus(key, e.id, ai);
    if (go && enabled) { do_warp(a, e); return true; }
    return false;
}

static void draw_map(void) {
    Area *a = g_show_area >= 0 && g_show_area < (int)g_areas.size() ? &g_areas[g_show_area] : nullptr;
    const Entry *e = nullptr;
    if (a)
        for (auto &x : a->entries)
            if (x.id == g_show) e = &x;
    float fs = ImGui::GetFontSize();
    ImGui::SetWindowFontScale(1.3f);
    ImGui::TextColored(ImVec4(0.93f, 0.76f, 0.33f, 1), "%s", a ? (e ? L_line(e->name).c_str() : L_line(a->name).c_str()) : L("Warp"));
    ImGui::SetWindowFontScale(1.0f);
    if (a) ImGui::TextDisabled("%s", e ? (std::string(L_line(a->name)) + "  ·  " + L_line(e->sub)).c_str() : L(kSecName[a->sec]));
    ImVec2 avail = ImGui::GetContentRegionAvail();
    float h = std::max(fs * 6, avail.y - fs * 1.3f * 3.5f);
    ImVec2 p0 = ImGui::GetCursorScreenPos(), p1(p0.x + avail.x, p0.y + h);
    ImGui::Dummy(ImVec2(avail.x, h));
    ImDrawList *dl = ImGui::GetWindowDrawList();
    dl->AddRectFilled(p0, p1, IM_COL32(16, 18, 26, 255), 10);
    if (!a) return;
    {  // under the map: what it shows
        char buf[64];
        snprintf(buf, sizeof buf, L("%d places"), (int)a->entries.size());
        std::string d = e ? e->desc : std::string(buf);
        ImGui::SetWindowFontScale(1.3f);
        ImGui::PushTextWrapPos(0);
        ImGui::TextUnformatted(d.c_str());
        ImGui::PopTextWrapPos();
        ImGui::SetWindowFontScale(1.0f);
    }
    const Geo &g = geo_of(a->level);
    if (!g.npts) return;
    ImVec2 a0(p0.x + 6, p0.y + 6), a1(p1.x - 6, p1.y - 6);
    dl->PushClipRect(a0, a1, true);
    float key_y = a1.y - fs - 8;
    a1.y -= fs + 14;  // (room for the key under the map)
    // land: a muted blue-green with a light coast, so the gold places stand out on it
    const ImU32 shape = IM_COL32(52, 74, 84, 255), shape_lit = IM_COL32(74, 104, 116, 255), coast = IM_COL32(128, 168, 176, 255);
    // the overview: the rooms seen from above (or, a level of side passages only, from the side)
    bool any_top = false;  // (oside: the overview from the side - a level of side passages only)
    for (auto &r : g.rooms) any_top |= !r.second.side;
    auto bounds = [&](int room, bool side, float *u0, float *u1, float *v0, float *v1) {
        *u0 = *v0 = 1e30f, *u1 = *v1 = -1e30f;
        for (auto &r : g.rooms) {
            if ((room >= 0 && r.first != room) || (room < 0 && r.second.side != side)) continue;
            const RoomBox &b = r.second;
            *u0 = std::min(*u0, b.x0), *u1 = std::max(*u1, b.x1);
            *v0 = std::min(*v0, side ? -b.y1 : b.z0), *v1 = std::max(*v1, side ? -b.y0 : b.z1);
        }
    };
    int sel_room = e && e->pos ? e->room : -1;
    bool split = sel_room >= 0 && g.rooms.size() > 1;
    ImVec2 o1 = split ? ImVec2(a1.x, (a0.y + a1.y) / 2 - 4) : a1;
    float u0, u1, v0, v1;
    bool oside = !any_top;
    bounds(-1, oside, &u0, &u1, &v0, &v1);
    View ov = view_for(a0, o1, oside, u0, u1, v0, v1);
    // a room as a box (its actors' spread), as LA's floor of rooms
    auto room_box = [&](const View &v, const RoomBox &b, ImU32 fill, ImU32 edge, float th) {
        ImVec2 p = v.at(b.x0, b.y1, b.z0), q = v.at(b.x1, b.y0, b.z1);
        ImVec2 lo(std::min(p.x, q.x) - 2, std::min(p.y, q.y) - 2), hi(std::max(p.x, q.x) + 2, std::max(p.y, q.y) + 2);
        dl->AddRectFilled(lo, hi, fill, 3);
        dl->AddRect(lo, hi, edge, 3, 0, th);
    };
    const ImU32 edge = coast, gold = IM_COL32(240, 196, 90, 230);
    if (g.rooms.size() > 1) {
        for (auto &r : g.rooms)
            if (r.second.side == oside) room_box(ov, r.second, r.first == sel_room ? shape_lit : shape, r.first == sel_room ? gold : edge, r.first == sel_room ? 2.0f : 1.0f);
    } else {
        draw_shape(dl, ov, a0, o1, g, -1, false, shape, coast);
    }
    if (a->sec == SEC_OW)  // (the overworld: the other areas' places too, dim)
        for (auto &o : g_areas)
            if (&o != a && o.sec == SEC_OW)
                for (auto &x : o.entries)
                    if (x.pos) draw_dot(dl, ov.at(x.x, x.y, x.z), false, false);
    for (int pass = 0; pass < 2; pass++)  // (the hot dot last: on top)
        for (auto &x : a->entries) {
            if (!x.pos || (&x == e) != (pass == 1)) continue;
            auto r = g.rooms.find(x.room);
            if (r != g.rooms.end() && r->second.side != oside) continue;
            draw_dot(dl, ov.at(x.x, x.y, x.z), &x == e, true);
        }
    if (split) {  // the room closer
        float mid = (a0.y + a1.y) / 2;
        dl->AddLine(ImVec2(a0.x + 8, mid), ImVec2(a1.x - 8, mid), IM_COL32(80, 72, 98, 255), 1);
        bool rs = g.rooms.at(sel_room).side;
        bounds(sel_room, rs, &u0, &u1, &v0, &v1);
        ImVec2 r0(a0.x, mid + 4);
        View rv = view_for(r0, a1, rs, u0, u1, v0, v1);
        room_box(rv, g.rooms.at(sel_room), shape_lit, coast, 1.5f);  // (a room has too few actors for a shape)
        for (int pass = 0; pass < 2; pass++)
            for (auto &x : a->entries)
                if (x.pos && x.room == sel_room && (&x == e) == (pass == 1)) draw_dot(dl, rv.at(x.x, x.y, x.z), &x == e, true);
    }
    {  // the key, bottom left: what the dots are
        float x = a0.x + 10, y = key_y;
        auto key = [&](bool lit, const char *what) {
            draw_dot(dl, ImVec2(x + 5, y + fs / 2), false, lit);
            x += 16;
            dl->AddText(ImVec2(x, y), IM_COL32(200, 204, 214, 255), what);
            x += ImGui::CalcTextSize(what).x + 20;
        };
        key(true, L("Places here"));
        if (a->sec == SEC_OW) key(false, L("Other areas"));
    }
    dl->PopClipRect();
}

extern "C" bool warp_other_tab_draw(float scale) {
    if (g_areas.empty()) build_places();
    const char *cur = warp_other_current_level();
    bool avail = warp_other_in_play() != 0;
    int frame = ImGui::GetFrameCount();
    g_back_took = false;
    if (g_areas.empty()) {
        ImGui::TextDisabled("%s", L("No places found in the game files."));
        return false;
    }
    if (frame - g_last_frame > 1) {  // (the tab just opened) open the area the player is in
        g_focus_prev.clear();
        for (int i = 0; i < (int)g_areas.size(); i++)
            if (area_here(g_areas[i], cur)) {
                g_open.insert("S" + std::to_string(g_areas[i].sec)), g_open.insert(area_key(g_areas[i]));
                if (g_show.empty() || g_show_area < 0) g_show_area = i, g_show = area_key(g_areas[i]);
            }
        if (g_open.empty()) g_open.insert("S0");
        if (g_show_area < 0) g_show_area = 0, g_show = area_key(g_areas[0]);
    }
    g_last_frame = frame;
    bool started = false;

    // test hooks: LARECOMP_WARP_MENU_PICK=<text> warps to the first place matching <text> through this tab;
    // LARECOMP_WARP_SHOW=<text> opens the list there and shows it on the map (<text>: a place's name or its locator)
    static int test_state = getenv("LARECOMP_WARP_MENU_PICK") || getenv("LARECOMP_WARP_SHOW") ? 1 : 0;
    if (test_state == 1) {
        const char *want = getenv("LARECOMP_WARP_MENU_PICK") ? getenv("LARECOMP_WARP_MENU_PICK") : getenv("LARECOMP_WARP_SHOW");
        for (int i = 0; i < (int)g_areas.size() && test_state == 1; i++)
            for (auto &e : g_areas[i].entries)
                if (matches(g_areas[i], e, want) || !strcmp(warp_other_place_locator(e.place), want)) {
                    g_open.insert("S" + std::to_string(g_areas[i].sec)), g_open.insert(area_key(g_areas[i]));
                    g_show = e.id, g_show_area = i, g_focus_req = "E" + e.id;
                    if (getenv("LARECOMP_WARP_MENU_PICK") && avail) do_warp(g_areas[i], e), started = true;
                    test_state = 2;
                    break;
                }
        test_state = 2;
    }

    // Left: an open area or section closes; on a place, its area closes and takes the cursor
    if (!g_focus_prev.empty() && opt_pressed_left() && !ui_text_busy() && !ImGui::IsPopupOpen("", ImGuiPopupFlags_AnyPopupId)) {
        std::string k = g_focus_prev;
        if (k[0] == 'E') {
            for (auto &a : g_areas)
                for (auto &e : a.entries)
                    if ("E" + e.id == k) g_open.erase(area_key(a)), g_focus_req = area_key(a);
        } else if (k[0] == 'A') {
            if (g_open.count(k)) g_open.erase(k);
            else { std::string s = "S" + k.substr(1, 1); g_open.erase(s), g_focus_req = s; }
        } else if (k[0] == 'S' && g_open.count(k)) {
            g_open.erase(k);
        }
    }
    g_focus_now.clear();

    if (!avail) {
        ImGui::TextDisabled("%s", L("Load a save to warp."));
        ImGui::Spacing();
    }
    opt_begin("##warp", scale, true);
    opt_compact();
#if PLAT_TOUCH
    {   // the left column's heading, level with the map box's X (as LA's Warp tab)
        float top = 10 * scale, bx = 44 * 1.35f * scale;
        ImGui::SetCursorPosY(top + (bx - ImGui::GetTextLineHeight()) / 2);
        ImGui::TextColored(plastic_col(plastic_theme().section), "%s", i18n_upper(L("Places")).c_str());
        ImGui::SetCursorPosY(top + bx + 4 * scale);
    }
    ImGui::BeginChild("##left_list", ImVec2(0, 0), ImGuiChildFlags_NavFlattened);
#endif
    ui_text_inline(true);
    opt_text("Search", g_filter, sizeof g_filter, "Search places...", NULL);
    ui_text_inline(false);
    bool searching = g_filter[0] != 0;
    for (int s = 0; s < SEC_N; s++) {
        std::string sk = "S" + std::to_string(s);
        std::vector<int> areas;
        for (int i = 0; i < (int)g_areas.size(); i++)
            if (g_areas[i].sec == s) {
                if (searching) {
                    bool hit = false;
                    for (auto &e : g_areas[i].entries) hit |= matches(g_areas[i], e, g_filter);
                    if (!hit) continue;
                }
                areas.push_back(i);
            }
        if (areas.empty()) continue;
        char v[16];
        snprintf(v, sizeof v, "%d", (int)areas.size());
        if (!searching) header(sk, L(kSecName[s]), v, g_open.count(sk) > 0, g_show, g_show_area);
        else opt_section(kSecName[s]);
        if (!searching && !g_open.count(sk)) continue;
        opt_indent(1);
        for (int ai : areas) {
            Area &a = g_areas[ai];
            std::string ak = area_key(a);
            char cnt[48];
            if (area_here(a, cur)) snprintf(cnt, sizeof cnt, "%s", L("You are here"));
            else snprintf(cnt, sizeof cnt, "%d", (int)a.entries.size());
            if (!searching) {
                header(ak, L_line(a.name).c_str(), cnt, g_open.count(ak) > 0, ak, ai);
                if (!g_open.count(ak)) continue;
            } else {
                opt_section(L_line(a.name).c_str());
            }
            opt_indent(1);
            for (auto &e : a.entries) {
                if (searching && !matches(a, e, g_filter)) continue;
                started |= entry_row(a, ai, e, avail);
            }
            opt_indent(-1);
        }
        opt_indent(-1);
    }
#if PLAT_TOUCH
    ImGui::EndChild();
#endif
    opt_split();
#if PLAT_TOUCH
    g_close_pressed = plastic_close_pane(44 * scale, scale);
#endif
    draw_map();
    opt_split_end();
    g_focus_prev = g_focus_now;
    return started;
}
