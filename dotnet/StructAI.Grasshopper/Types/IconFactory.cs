using System.Collections.Concurrent;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Text;

namespace StructAI.Grasshopper.Types;

/// <summary>
/// Generates and caches crisp 24x24 component and assembly icons.
/// </summary>
public static class IconFactory
{
    private static readonly ConcurrentDictionary<(string Label, int Argb), Bitmap> Cache = new();

    public static Bitmap Create(string label, Color backgroundColor)
    {
        string normalized = string.IsNullOrWhiteSpace(label) ? "SA" : label.Trim().ToUpperInvariant();
        if (normalized.Length > 3)
        {
            normalized = normalized[..3];
        }

        return Cache.GetOrAdd((normalized, backgroundColor.ToArgb()), static key => Render(key.Label, Color.FromArgb(key.Argb)));
    }

    private static Bitmap Render(string label, Color backgroundColor)
    {
        var bmp = new Bitmap(24, 24);
        using Graphics g = Graphics.FromImage(bmp);
        g.SmoothingMode = SmoothingMode.AntiAlias;
        g.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;
        g.Clear(Color.Transparent);

        using var bgPath = CreateRoundedRect(new RectangleF(1f, 1f, 21f, 21f), 4f);
        using var bgBrush = new SolidBrush(backgroundColor);
        using var borderPen = new Pen(ControlPaint.Dark(backgroundColor, 0.25f), 1.2f);
        g.FillPath(bgBrush, bgPath);
        g.DrawPath(borderPen, bgPath);

        float fontSize = label.Length switch
        {
            <= 2 => 8.0f,
            _ => 6.4f,
        };
        using var font = new Font("Segoe UI", fontSize, FontStyle.Bold, GraphicsUnit.Point);
        using var textBrush = new SolidBrush(Color.White);
        using var format = new StringFormat
        {
            Alignment = StringAlignment.Center,
            LineAlignment = StringAlignment.Center,
        };

        g.DrawString(label, font, textBrush, new RectangleF(0.5f, 1.0f, 23f, 22f), format);
        return bmp;
    }

    private static GraphicsPath CreateRoundedRect(RectangleF bounds, float radius)
    {
        float diameter = radius * 2f;
        var path = new GraphicsPath();
        path.AddArc(bounds.X, bounds.Y, diameter, diameter, 180, 90);
        path.AddArc(bounds.Right - diameter, bounds.Y, diameter, diameter, 270, 90);
        path.AddArc(bounds.Right - diameter, bounds.Bottom - diameter, diameter, diameter, 0, 90);
        path.AddArc(bounds.X, bounds.Bottom - diameter, diameter, diameter, 90, 90);
        path.CloseFigure();
        return path;
    }
}
