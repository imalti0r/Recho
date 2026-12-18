using System;
using System.Windows;
using System.Windows.Media;
using System.Windows.Threading;

namespace Recho.Desktop
{
    /// <summary>
    /// The launcher's backdrop, drawn as vectors so the app ships no artwork: a golden moon over a
    /// teal lake, misty ridges, a far treeline, a broken ruin and a faint compass rose around the
    /// moon. Every measurement is a fraction of the element's size, so it holds at any window size.
    /// </summary>
    public sealed class Landscape : FrameworkElement
    {
        private const int Seed = 20261217;

        private readonly DispatcherTimer _clock;
        private double _t;

        // The land, water and scrims never change; only the stars, the reflection and the
        // specks do. Caching the still layers keeps the animation from rebuilding hundreds of
        // geometries every tick.
        private DrawingGroup _land;
        private DrawingGroup _scrim;
        private Size _cacheSize;

        public Landscape()
        {
            IsHitTestVisible = false;
            ClipToBounds = true;

            _clock = new DispatcherTimer(DispatcherPriority.Background) { Interval = TimeSpan.FromMilliseconds(90) };
            _clock.Tick += (s, e) =>
            {
                _t += 0.07;
                InvalidateVisual();
            };
            Loaded += (s, e) => _clock.Start();
            Unloaded += (s, e) => _clock.Stop();
        }

        protected override void OnRender(DrawingContext dc)
        {
            double w = ActualWidth, h = ActualHeight;
            if (w < 8 || h < 8) return;

            double u = Math.Min(w, h);
            double horizon = h * 0.60;
            double cx = w * 0.335, cy = h * 0.265, r = u * 0.132;

            if (_land == null || _cacheSize.Width != w || _cacheSize.Height != h)
                BuildCache(w, h, horizon, cx, r);

            dc.PushClip(new RectangleGeometry(new Rect(0, 0, w, h)));

            DrawSky(dc, w, h, horizon);
            DrawStars(dc, w, h, cx, cy, r);
            DrawMoon(dc, cx, cy, r);
            DrawCompass(dc, cx, cy, r);

            dc.DrawDrawing(_land);
            DrawReflection(dc, w, h, horizon, cx, r);
            DrawSpecks(dc, w, h, horizon);
            dc.DrawDrawing(_scrim);

            dc.Pop();
        }

        private void BuildCache(double w, double h, double horizon, double cx, double r)
        {
            var land = new DrawingGroup();
            using (DrawingContext dc = land.Open())
            {
                DrawRidges(dc, w, h, horizon);
                DrawTreeline(dc, w, h, horizon);
                DrawRuins(dc, w * 0.455, horizon + 4, h * 0.052);
                DrawLake(dc, w, h, horizon, cx, r);
            }
            land.Freeze();

            var scrim = new DrawingGroup();
            using (DrawingContext dc = scrim.Open())
            {
                DrawScrims(dc, w, h);
            }
            scrim.Freeze();

            _land = land;
            _scrim = scrim;
            _cacheSize = new Size(w, h);
        }

        // ---- sky ---------------------------------------------------------------------------

        private static void DrawSky(DrawingContext dc, double w, double h, double horizon)
        {
            double hy = horizon / h;

            var sky = new LinearGradientBrush { StartPoint = new Point(0, 0), EndPoint = new Point(0.12, 1) };
            sky.GradientStops.Add(new GradientStop(Col(2, 8, 9), 0.00));
            sky.GradientStops.Add(new GradientStop(Col(5, 18, 17), 0.28));
            sky.GradientStops.Add(new GradientStop(Col(9, 33, 29), 0.46));
            sky.GradientStops.Add(new GradientStop(Col(18, 60, 50), hy));
            sky.GradientStops.Add(new GradientStop(Col(10, 34, 30), Math.Min(1, hy + 0.001)));
            sky.GradientStops.Add(new GradientStop(Col(3, 11, 10), 1));
            sky.Freeze();
            dc.DrawRectangle(sky, null, new Rect(0, 0, w, h));
        }

        private void DrawStars(DrawingContext dc, double w, double h, double cx, double cy, double r)
        {
            for (int i = 0; i < 120; i++)
            {
                double x = Rnd(i, 3) * w;
                double y = Rnd(i, 7) * h * 0.55;
                double d = Math.Sqrt((x - cx) * (x - cx) + (y - cy) * (y - cy));
                if (d < r * 2.4) continue;

                double size = 0.5 + Rnd(i, 11) * 1.0;
                double twinkle = 0.45 + 0.55 * Math.Abs(Math.Sin(_t * 1.3 + Rnd(i, 13) * 9));
                byte a = (byte)((24 + Rnd(i, 17) * 84) * twinkle);
                dc.DrawEllipse(new SolidColorBrush(Color.FromArgb(a, 228, 234, 216)), null,
                               new Point(x, y), size, size);
            }
        }

        private void DrawMoon(DrawingContext dc, double cx, double cy, double r)
        {
            double pulse = 1 + 0.018 * Math.Sin(_t * 0.6);
            for (int i = 0; i < 3; i++)
            {
                double rr = r * (2.5 + i * 1.05) * pulse;
                var halo = new RadialGradientBrush();
                halo.GradientStops.Add(new GradientStop(Color.FromArgb((byte)(24 - i * 7), 255, 214, 138), 0));
                halo.GradientStops.Add(new GradientStop(Color.FromArgb((byte)(11 - i * 3), 255, 206, 130), 0.45));
                halo.GradientStops.Add(new GradientStop(Color.FromArgb(0, 255, 200, 120), 1));
                halo.Freeze();
                dc.DrawEllipse(halo, null, new Point(cx, cy), rr, rr);
            }

            var disc = new RadialGradientBrush
            {
                Center = new Point(0.5, 0.5),
                GradientOrigin = new Point(0.36, 0.33),
                RadiusX = 0.78,
                RadiusY = 0.78,
            };
            disc.GradientStops.Add(new GradientStop(Col(255, 250, 228), 0.00));
            disc.GradientStops.Add(new GradientStop(Col(250, 232, 185), 0.38));
            disc.GradientStops.Add(new GradientStop(Col(234, 197, 131), 0.72));
            disc.GradientStops.Add(new GradientStop(Col(200, 152, 86), 1.00));
            disc.Freeze();
            dc.DrawEllipse(disc, new Pen(new SolidColorBrush(Color.FromArgb(80, 255, 233, 190)), 1),
                           new Point(cx, cy), r, r);

            // A few faint maria so the disc is not a flat sticker.
            var mark = new SolidColorBrush(Color.FromArgb(18, 168, 118, 58));
            mark.Freeze();
            dc.DrawEllipse(mark, null, new Point(cx - r * 0.34, cy - r * 0.10), r * 0.30, r * 0.26);
            dc.DrawEllipse(mark, null, new Point(cx + r * 0.22, cy + r * 0.34), r * 0.20, r * 0.17);
            dc.DrawEllipse(mark, null, new Point(cx + r * 0.40, cy - r * 0.36), r * 0.13, r * 0.11);
        }

        private static void DrawCompass(DrawingContext dc, double cx, double cy, double r)
        {
            var thin = new Pen(new SolidColorBrush(Color.FromArgb(40, 240, 209, 142)), 1);
            var faint = new Pen(new SolidColorBrush(Color.FromArgb(24, 240, 209, 142)), 1);
            thin.Freeze();
            faint.Freeze();

            dc.DrawEllipse(null, thin, new Point(cx, cy), r * 1.32, r * 1.32);
            dc.DrawEllipse(null, faint, new Point(cx, cy), r * 1.58, r * 1.58);
            dc.DrawEllipse(null, faint, new Point(cx, cy), r * 1.84, r * 1.84);

            for (int i = 0; i < 96; i++)
            {
                double a = i * Math.PI * 2 / 96;
                bool major = i % 8 == 0;
                double inner = r * 1.32, outer = r * (major ? 1.44 : 1.37);
                dc.DrawLine(major ? thin : faint,
                    new Point(cx + Math.Cos(a) * inner, cy + Math.Sin(a) * inner),
                    new Point(cx + Math.Cos(a) * outer, cy + Math.Sin(a) * outer));
            }

            dc.DrawLine(faint, new Point(cx - r * 2.1, cy), new Point(cx + r * 2.1, cy));
            dc.DrawLine(faint, new Point(cx, cy - r * 2.1), new Point(cx, cy + r * 2.1));

            var diamond = new StreamGeometry();
            using (StreamGeometryContext g = diamond.Open())
            {
                g.BeginFigure(new Point(cx, cy - r * 1.70), false, true);
                g.LineTo(new Point(cx + r * 1.70, cy), true, false);
                g.LineTo(new Point(cx, cy + r * 1.70), true, false);
                g.LineTo(new Point(cx - r * 1.70, cy), true, false);
            }
            diamond.Freeze();
            dc.DrawGeometry(null, faint, diamond);
        }

        // ---- land --------------------------------------------------------------------------

        private struct RidgeLayer
        {
            public double Amp, Phase, Freq, Lift;
            public Color Tint;
        }

        private static void DrawRidges(DrawingContext dc, double w, double h, double horizon)
        {
            RidgeLayer[] layers =
            {
                new RidgeLayer { Amp = h * 0.055, Phase = 0.9, Freq = 1.10, Lift = -0.004, Tint = Col(26, 66, 60) },
                new RidgeLayer { Amp = h * 0.090, Phase = 2.4, Freq = 0.85, Lift = -0.002, Tint = Col(17, 47, 44) },
                new RidgeLayer { Amp = h * 0.130, Phase = 4.1, Freq = 0.72, Lift = 0.006, Tint = Col(10, 31, 29) },
                new RidgeLayer { Amp = h * 0.170, Phase = 5.6, Freq = 0.58, Lift = 0.016, Tint = Col(5, 17, 15) },
            };

            for (int i = 0; i < layers.Length; i++)
            {
                double baseY = horizon + h * layers[i].Lift;
                var brush = new SolidColorBrush(layers[i].Tint);
                brush.Freeze();
                dc.DrawGeometry(brush, null, Ridge(w, baseY, layers[i].Amp, layers[i].Phase, layers[i].Freq, i));

                if (i < layers.Length - 1)
                {
                    double bandTop = baseY - layers[i].Amp * 1.05;
                    double bandH = layers[i].Amp * 1.4 + h * 0.05;
                    var mist = new LinearGradientBrush { StartPoint = new Point(0, 0), EndPoint = new Point(0, 1) };
                    mist.GradientStops.Add(new GradientStop(Color.FromArgb(0, 176, 214, 198), 0));
                    mist.GradientStops.Add(new GradientStop(Color.FromArgb((byte)(26 - i * 6), 168, 208, 192), 0.55));
                    mist.GradientStops.Add(new GradientStop(Color.FromArgb(0, 168, 208, 192), 1));
                    mist.Freeze();
                    dc.DrawRectangle(mist, null, new Rect(0, bandTop, w, bandH));
                }
            }
        }

        private static Geometry Ridge(double w, double baseY, double amp, double phase, double freq, int salt)
        {
            var geo = new StreamGeometry();
            using (StreamGeometryContext g = geo.Open())
            {
                g.BeginFigure(new Point(-4, baseY + 8), true, true);
                const int steps = 110;
                for (int i = 0; i <= steps; i++)
                {
                    double t = (double)i / steps;
                    double x = -4 + t * (w + 8);
                    double s = t * Math.PI * 2 * freq;
                    double y = baseY
                               - amp * (0.26 + 0.74 * Math.Abs(Math.Sin(s + phase)))
                               - amp * 0.20 * Math.Sin(s * 3.7 + phase * 2.1 + salt * 1.9)
                               - amp * 0.07 * Math.Sin(s * 9.4 + salt * 3.3);
                    g.LineTo(new Point(x, y), true, false);
                }
                g.LineTo(new Point(w + 4, baseY + 8), true, false);
            }
            geo.Freeze();
            return geo;
        }

        /// <summary>A thin row of small pines along the far shore, plus a few taller ones on the left.</summary>
        private static void DrawTreeline(DrawingContext dc, double w, double h, double horizon)
        {
            var dark = new SolidColorBrush(Col(3, 12, 11));
            dark.Freeze();

            // Taller pines left of the moon, standing on the last ridge.
            (double X, double H, double W)[] near =
            {
                (0.038, 0.088, 0.016),
                (0.070, 0.112, 0.020),
                (0.101, 0.074, 0.014),
                (0.128, 0.096, 0.017),
                (0.158, 0.066, 0.012),
                (0.640, 0.082, 0.015),
                (0.672, 0.108, 0.019),
                (0.706, 0.072, 0.013),
                (0.930, 0.092, 0.017),
                (0.962, 0.068, 0.013),
            };

            foreach ((double x, double hh, double ww) in near)
            {
                double px = w * x;
                double baseY = horizon + h * 0.014;
                Pine(dc, dark, px, baseY, h * hh, w * ww);
            }

            // A dense low treeline right at the water's edge.
            for (int i = 0; i < 46; i++)
            {
                double x = Rnd(i, 41) * w;
                double hh = h * (0.012 + Rnd(i, 43) * 0.020);
                double ww = w * (0.006 + Rnd(i, 47) * 0.006);
                Pine(dc, dark, x, horizon + h * 0.016, hh, ww);
            }
        }

        private static void Pine(DrawingContext dc, Brush brush, double px, double baseY, double hh, double half)
        {
            dc.DrawRectangle(brush, null, new Rect(px - half * 0.10, baseY - hh * 0.28, half * 0.20, hh * 0.30));

            for (int tier = 0; tier < 4; tier++)
            {
                double ty = baseY - hh + hh * (tier * 0.205);
                double th = hh * 0.34;
                double tw = half * (1.0 - tier * 0.19);

                var g = new StreamGeometry();
                using (StreamGeometryContext c = g.Open())
                {
                    c.BeginFigure(new Point(px, ty), true, true);
                    c.LineTo(new Point(px + tw, ty + th), true, false);
                    c.LineTo(new Point(px + tw * 0.44, ty + th * 0.86), true, false);
                    c.LineTo(new Point(px + tw * 0.88, ty + th * 1.10), true, false);
                    c.LineTo(new Point(px - tw * 0.88, ty + th * 1.10), true, false);
                    c.LineTo(new Point(px - tw * 0.44, ty + th * 0.86), true, false);
                    c.LineTo(new Point(px - tw, ty + th), true, false);
                }
                g.Freeze();
                dc.DrawGeometry(brush, null, g);
            }
        }

        private static void DrawRuins(DrawingContext dc, double x, double baseY, double s)
        {
            var stone = new SolidColorBrush(Col(4, 14, 13));
            stone.Freeze();
            var rim = new Pen(new SolidColorBrush(Color.FromArgb(105, 226, 194, 132)), 1);
            rim.Freeze();

            // Left pillar, snapped off low; its stump is the broken arch spring.
            var left = new StreamGeometry();
            using (StreamGeometryContext g = left.Open())
            {
                g.BeginFigure(new Point(x - s * 1.00, baseY), true, true);
                g.LineTo(new Point(x - s * 1.02, baseY - s * 2.30), true, false);
                g.LineTo(new Point(x - s * 0.72, baseY - s * 2.05), true, false);
                g.LineTo(new Point(x - s * 0.58, baseY), true, false);
            }
            left.Freeze();
            dc.DrawGeometry(stone, null, left);
            dc.DrawLine(rim, new Point(x - s * 1.01, baseY - s * 2.26), new Point(x - s * 1.01, baseY - s * 0.04));

            // Right pillar, taller, with a capital.
            var right = new StreamGeometry();
            using (StreamGeometryContext g = right.Open())
            {
                g.BeginFigure(new Point(x + s * 0.34, baseY), true, true);
                g.LineTo(new Point(x + s * 0.36, baseY - s * 2.70), true, false);
                g.LineTo(new Point(x + s * 0.80, baseY - s * 2.70), true, false);
                g.LineTo(new Point(x + s * 0.78, baseY), true, false);
            }
            right.Freeze();
            dc.DrawGeometry(stone, null, right);
            dc.DrawLine(rim, new Point(x + s * 0.35, baseY - s * 2.66), new Point(x + s * 0.35, baseY - s * 0.04));

            // The arch springing from the left stump up to the right capital.
            var arc = new StreamGeometry();
            using (StreamGeometryContext g = arc.Open())
            {
                g.BeginFigure(new Point(x - s * 0.72, baseY - s * 2.10), false, false);
                g.ArcTo(new Point(x + s * 0.40, baseY - s * 2.62), new Size(s * 0.95, s * 0.95), 0, false,
                        SweepDirection.Counterclockwise, true, false);
            }
            arc.Freeze();
            dc.DrawGeometry(null, new Pen(new SolidColorBrush(Color.FromArgb(120, 226, 194, 132)), Math.Max(1.2, s * 0.055)), arc);

            // A fallen lintel at the foot.
            var lintel = new StreamGeometry();
            using (StreamGeometryContext g = lintel.Open())
            {
                g.BeginFigure(new Point(x - s * 0.52, baseY), true, true);
                g.LineTo(new Point(x - s * 0.10, baseY - s * 0.56), true, false);
                g.LineTo(new Point(x + s * 0.24, baseY - s * 0.42), true, false);
                g.LineTo(new Point(x - s * 0.16, baseY), true, false);
            }
            lintel.Freeze();
            dc.DrawGeometry(stone, null, lintel);
        }

        private void DrawLake(DrawingContext dc, double w, double h, double horizon, double cx, double r)
        {
            double lakeH = h - horizon;

            var water = new LinearGradientBrush { StartPoint = new Point(0, 0), EndPoint = new Point(0.05, 1) };
            water.GradientStops.Add(new GradientStop(Col(21, 63, 56), 0.00));
            water.GradientStops.Add(new GradientStop(Col(9, 30, 27), 0.20));
            water.GradientStops.Add(new GradientStop(Col(4, 14, 13), 0.48));
            water.GradientStops.Add(new GradientStop(Col(2, 7, 7), 1.00));
            water.Freeze();
            dc.DrawRectangle(water, null, new Rect(0, horizon, w, lakeH));

            dc.PushClip(new RectangleGeometry(new Rect(0, horizon, w, lakeH)));

            // Warm light spilling from the moon down the water, kept to the upper third.
            var glow = new RadialGradientBrush
            {
                Center = new Point(0.5, 0.30),
                GradientOrigin = new Point(0.5, 0.30),
                RadiusX = 0.5,
                RadiusY = 0.5,
            };
            glow.GradientStops.Add(new GradientStop(Color.FromArgb(48, 255, 214, 146), 0));
            glow.GradientStops.Add(new GradientStop(Color.FromArgb(18, 255, 208, 136), 0.42));
            glow.GradientStops.Add(new GradientStop(Color.FromArgb(0, 255, 200, 120), 1));
            glow.Freeze();
            dc.DrawEllipse(glow, null, new Point(cx, horizon + lakeH * 0.24), r * 2.9, lakeH * 0.72);

            // Two dark ripple lines for depth, well away from the reflection.
            var ripple = new Pen(new SolidColorBrush(Color.FromArgb(34, 2, 10, 9)), 1.4);
            ripple.Freeze();
            for (int i = 0; i < 5; i++)
            {
                double y = horizon + lakeH * (0.34 + i * 0.12);
                double half = w * (0.14 + 0.06 * i);
                double x = w * (0.20 + 0.14 * i);
                dc.DrawEllipse(null, ripple, new Point(x, y), half, 1.1);
            }

            dc.Pop();

            // The horizon itself: one thin gold thread.
            var line = new LinearGradientBrush { StartPoint = new Point(0, 0), EndPoint = new Point(1, 0) };
            line.GradientStops.Add(new GradientStop(Color.FromArgb(0, 255, 224, 168), 0));
            line.GradientStops.Add(new GradientStop(Color.FromArgb(48, 255, 224, 168), 0.26));
            line.GradientStops.Add(new GradientStop(Color.FromArgb(110, 255, 230, 180), 0.44));
            line.GradientStops.Add(new GradientStop(Color.FromArgb(36, 255, 224, 168), 0.72));
            line.GradientStops.Add(new GradientStop(Color.FromArgb(0, 255, 224, 168), 1));
            line.Freeze();
            dc.DrawRectangle(line, null, new Rect(0, horizon - 0.5, w, 1.3));
        }

        /// <summary>The moon's broken reflection on the water, animated.</summary>
        private void DrawReflection(DrawingContext dc, double w, double h, double horizon, double cx, double r)
        {
            double lakeH = h - horizon;

            dc.PushClip(new RectangleGeometry(new Rect(0, horizon, w, lakeH)));

            const int bands = 20;
            for (int i = 0; i < bands; i++)
            {
                double t = (double)i / bands;
                double y = horizon + 2 + lakeH * Math.Pow(t, 1.25) * 0.30;
                double halfW = r * (0.90 - 0.44 * t) * (0.86 + 0.24 * Math.Sin(_t * 0.9 + i * 1.7));
                double xOff = Math.Sin(_t * 2.2 + i * 0.9) * r * 0.09;
                byte a = (byte)(Math.Max(0, 58 * (1 - t * 0.9)) * (0.7 + 0.3 * Math.Abs(Math.Sin(_t + i))));
                var band = new SolidColorBrush(Color.FromArgb(a, 255, 226, 168));
                band.Freeze();
                dc.DrawEllipse(band, null, new Point(cx + xOff, y), halfW, 0.7 + t * 1.5);
            }

            dc.Pop();
        }

        private void DrawSpecks(DrawingContext dc, double w, double h, double horizon)
        {
            for (int i = 0; i < 56; i++)
            {
                double x = w * (0.03 + Rnd(i, 23) * 0.92);
                double y = horizon - h * 0.05 + Rnd(i, 29) * h * 0.38;
                double size = 0.7 + Rnd(i, 31) * 1.4;
                double glow = 0.35 + 0.65 * Math.Abs(Math.Sin(_t * 1.1 + Rnd(i, 37) * 8));
                byte a = (byte)(60 + 130 * glow);

                var halo = new RadialGradientBrush();
                halo.GradientStops.Add(new GradientStop(Color.FromArgb((byte)(a / 3), 255, 222, 158), 0));
                halo.GradientStops.Add(new GradientStop(Color.FromArgb(0, 255, 210, 140), 1));
                halo.Freeze();
                dc.DrawEllipse(halo, null, new Point(x, y), size * 3.0, size * 3.0);

                var core = new SolidColorBrush(Color.FromArgb(a, 255, 234, 190));
                core.Freeze();
                dc.DrawEllipse(core, null, new Point(x, y), size * 0.55, size * 0.55);
            }
        }

        private static void DrawScrims(DrawingContext dc, double w, double h)
        {
            // Bottom: the title sits on deep water, so fade the lake to near-black under it.
            var bottom = new LinearGradientBrush { StartPoint = new Point(0, 0), EndPoint = new Point(0, 1) };
            bottom.GradientStops.Add(new GradientStop(Color.FromArgb(0, 2, 8, 7), 0.44));
            bottom.GradientStops.Add(new GradientStop(Color.FromArgb(150, 2, 8, 7), 0.72));
            bottom.GradientStops.Add(new GradientStop(Color.FromArgb(226, 2, 7, 6), 1));
            bottom.Freeze();
            dc.DrawRectangle(bottom, null, new Rect(0, 0, w, h));

            // Right: the panel edge needs a quiet run-up.
            var right = new LinearGradientBrush { StartPoint = new Point(0, 0), EndPoint = new Point(1, 0) };
            right.GradientStops.Add(new GradientStop(Color.FromArgb(0, 4, 12, 11), 0.55));
            right.GradientStops.Add(new GradientStop(Color.FromArgb(96, 4, 12, 11), 0.80));
            right.GradientStops.Add(new GradientStop(Color.FromArgb(180, 4, 12, 11), 1));
            right.Freeze();
            dc.DrawRectangle(right, null, new Rect(0, 0, w, h));

            // Vignette and a breath of darkness at the very top for the window controls.
            var vignette = new RadialGradientBrush
            {
                Center = new Point(0.34, 0.42),
                GradientOrigin = new Point(0.34, 0.42),
                RadiusX = 0.90,
                RadiusY = 0.90,
            };
            vignette.GradientStops.Add(new GradientStop(Color.FromArgb(0, 0, 0, 0), 0.40));
            vignette.GradientStops.Add(new GradientStop(Color.FromArgb(56, 0, 0, 0), 0.76));
            vignette.GradientStops.Add(new GradientStop(Color.FromArgb(120, 0, 0, 0), 1));
            vignette.Freeze();
            dc.DrawRectangle(vignette, null, new Rect(0, 0, w, h));

            var top = new LinearGradientBrush { StartPoint = new Point(0, 0), EndPoint = new Point(0, 1) };
            top.GradientStops.Add(new GradientStop(Color.FromArgb(150, 2, 8, 8), 0));
            top.GradientStops.Add(new GradientStop(Color.FromArgb(0, 2, 8, 8), 1));
            top.Freeze();
            dc.DrawRectangle(top, null, new Rect(0, 0, w, h * 0.15));
        }

        // ---- helpers -----------------------------------------------------------------------

        private static Color Col(byte r, byte g, byte b) => Color.FromRgb(r, g, b);

        private static double Rnd(int i, int salt)
        {
            double v = Math.Sin((i + 1) * 12.9898 + salt * 78.233 + Seed * 0.0001) * 43758.5453;
            return v - Math.Floor(v);
        }
    }
}
