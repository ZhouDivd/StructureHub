using System.Drawing;
using Grasshopper.Kernel;
using Grasshopper.Kernel.Types;
using Rhino.Display;
using Rhino.Geometry;
using StructAI.Core;

namespace StructAI.Grasshopper.Types;

/// <summary>
/// Payload carried by <see cref="StructAIElementGoo"/> containing raw structural geometry or document metadata.
/// </summary>
public sealed class StructAIElementPayload
{
    public RawLineElement? Line { get; set; }
    public RawAreaElement? Area { get; set; }
    public RawPointElement? Point { get; set; }
    public Dictionary<string, string>? Metadata { get; set; }

    public Line? PreviewLine { get; set; }
    public Brep? PreviewBrep { get; set; }
    public Point3d? PreviewPoint { get; set; }

    public StructAIElementPayload Clone()
    {
        return new StructAIElementPayload
        {
            Line = Line == null
                ? null
                : new RawLineElement(
                    (double[])Line.Start.Clone(),
                    (double[])Line.End.Clone(),
                    new Dictionary<string, string>(Line.UserText, StringComparer.OrdinalIgnoreCase),
                    Line.LayerName,
                    Line.ObjectName),
            Area = Area == null
                ? null
                : new RawAreaElement(
                    Area.Vertices.Select(v => (double[])v.Clone()).ToList(),
                    new Dictionary<string, string>(Area.UserText, StringComparer.OrdinalIgnoreCase),
                    Area.LayerName,
                    Area.ObjectName),
            Point = Point == null
                ? null
                : new RawPointElement(
                    (double[])Point.Point.Clone(),
                    new Dictionary<string, string>(Point.UserText, StringComparer.OrdinalIgnoreCase),
                    Point.LayerName,
                    Point.ObjectName),
            Metadata = Metadata == null
                ? null
                : new Dictionary<string, string>(Metadata, StringComparer.OrdinalIgnoreCase),
            PreviewLine = PreviewLine,
            PreviewBrep = PreviewBrep?.DuplicateBrep(),
            PreviewPoint = PreviewPoint,
        };
    }
}

/// <summary>
/// Grasshopper Goo wrapper for a single <see cref="StructAIElementPayload"/> with viewport preview support.
/// </summary>
public sealed class StructAIElementGoo : GH_Goo<StructAIElementPayload>, IGH_PreviewData
{
    private static readonly DisplayMaterial SlabPreviewMaterial = CreateTranslucentMaterial(Color.FromArgb(95, 158, 160), 0.35);
    private static readonly DisplayMaterial WallPreviewMaterial = CreateTranslucentMaterial(Color.FromArgb(106, 90, 205), 0.35);

    public StructAIElementGoo()
    {
    }

    public StructAIElementGoo(StructAIElementPayload? payload)
    {
        if (payload != null)
        {
            Value = payload;
        }
    }

    public override bool IsValid =>
        Value != null
        && (Value.Line != null || Value.Area != null || Value.Point != null || Value.Metadata != null);

    public override string TypeName => "StructAI Element";

    public override string TypeDescription => "StructAI structural element or metadata payload";

    public override IGH_Goo Duplicate() => new StructAIElementGoo(Value?.Clone());

    public override string ToString()
    {
        if (Value == null)
        {
            return "Null StructAI Element";
        }
        if (Value.Line != null)
        {
            Value.Line.UserText.TryGetValue("str.role", out string? role);
            Value.Line.UserText.TryGetValue("str.section", out string? sec);
            return $"StructAI Line ({role ?? "member"}, {sec ?? "default"})";
        }
        if (Value.Area != null)
        {
            Value.Area.UserText.TryGetValue("str.role", out string? role);
            Value.Area.UserText.TryGetValue("str.section", out string? sec);
            return $"StructAI Area ({role ?? "slab"}, {sec ?? "default"}, {Value.Area.Vertices.Count}V)";
        }
        if (Value.Point != null)
        {
            Value.Point.UserText.TryGetValue("str.role", out string? role);
            Value.Point.UserText.TryGetValue("str.restraint", out string? rest);
            return $"StructAI Point ({role ?? "node"}, {rest ?? "free"})";
        }
        if (Value.Metadata != null)
        {
            return $"StructAI Metadata ({Value.Metadata.Count} keys)";
        }
        return "Empty StructAI Element";
    }

    public override bool CastFrom(object source)
    {
        if (source is StructAIElementPayload payload)
        {
            Value = payload;
            return true;
        }
        if (source is StructAIElementGoo other && other.Value != null)
        {
            Value = other.Value.Clone();
            return true;
        }
        return false;
    }

    public override bool CastTo<Q>(ref Q target)
    {
        if (Value != null && typeof(Q).IsAssignableFrom(typeof(StructAIElementPayload)))
        {
            target = (Q)(object)Value;
            return true;
        }
        if (Value?.PreviewLine is Line line && typeof(Q) == typeof(GH_Line))
        {
            target = (Q)(object)new GH_Line(line);
            return true;
        }
        if (Value?.PreviewBrep is Brep brep && typeof(Q) == typeof(GH_Brep))
        {
            target = (Q)(object)new GH_Brep(brep);
            return true;
        }
        if (Value?.PreviewPoint is Point3d pt && typeof(Q) == typeof(GH_Point))
        {
            target = (Q)(object)new GH_Point(pt);
            return true;
        }
        return false;
    }

    public BoundingBox ClippingBox
    {
        get
        {
            if (Value == null)
            {
                return BoundingBox.Empty;
            }

            BoundingBox box = BoundingBox.Empty;
            if (Value.PreviewLine is Line line && line.IsValid)
            {
                box.Union(line.BoundingBox);
            }
            if (Value.PreviewBrep is Brep brep && brep.IsValid)
            {
                box.Union(brep.GetBoundingBox(false));
            }
            if (Value.PreviewPoint is Point3d pt && pt.IsValid)
            {
                var half = new Vector3d(0.25, 0.25, 0.25);
                box.Union(new BoundingBox(pt - half, pt + half));
            }
            return box;
        }
    }

    public void DrawViewportWires(GH_PreviewWireArgs args)
    {
        if (Value == null)
        {
            return;
        }

        if (Value.PreviewLine is Line line && line.IsValid)
        {
            Color color = ResolveLineColor(Value.Line);
            args.Pipeline.DrawLine(line, color, Math.Max(2, args.Thickness));
        }

        if (Value.PreviewBrep is Brep brep && brep.IsValid)
        {
            Color wireColor = ResolveAreaWireColor(Value.Area);
            args.Pipeline.DrawBrepWires(brep, wireColor, 1);
        }

        if (Value.PreviewPoint is Point3d pt && pt.IsValid)
        {
            bool isSupport = IsSupportPoint(Value.Point);
            Color ptColor = isSupport ? Color.Crimson : Color.DarkOrange;
            PointStyle style = isSupport ? PointStyle.X : PointStyle.RoundSimple;
            args.Pipeline.DrawPoint(pt, style, isSupport ? 6 : 5, ptColor);
        }
    }

    public void DrawViewportMeshes(GH_PreviewMeshArgs args)
    {
        if (Value?.PreviewBrep is not Brep brep || !brep.IsValid)
        {
            return;
        }

        DisplayMaterial mat = IsWallArea(Value.Area) ? WallPreviewMaterial : SlabPreviewMaterial;
        args.Pipeline.DrawBrepShaded(brep, mat);
    }

    private static Color ResolveLineColor(RawLineElement? line)
    {
        if (line != null && line.UserText.TryGetValue("str.role", out string? role))
        {
            return role.Trim().ToLowerInvariant() switch
            {
                "column" => Color.SteelBlue,
                "beam" => Color.DarkOrange,
                "brace" or "truss" => Color.Crimson,
                _ => Color.SteelBlue,
            };
        }
        return Color.SteelBlue;
    }

    private static Color ResolveAreaWireColor(RawAreaElement? area)
        => IsWallArea(area) ? Color.SlateBlue : Color.CadetBlue;

    private static bool IsWallArea(RawAreaElement? area)
        => area != null
           && area.UserText.TryGetValue("str.role", out string? role)
           && role.Trim().Equals("wall", StringComparison.OrdinalIgnoreCase);

    private static bool IsSupportPoint(RawPointElement? point)
    {
        if (point == null)
        {
            return false;
        }
        if (point.UserText.ContainsKey("str.restraint"))
        {
            return true;
        }
        return point.UserText.TryGetValue("str.role", out string? role)
               && role.Trim().Equals("support", StringComparison.OrdinalIgnoreCase);
    }

    private static DisplayMaterial CreateTranslucentMaterial(Color color, double transparency)
        => new(color, transparency);
}

/// <summary>
/// Grasshopper Goo wrapper for an assembled <see cref="UsmModel"/>.
/// </summary>
public sealed class StructAIModelGoo : GH_Goo<UsmModel>
{
    public StructAIModelGoo()
    {
    }

    public StructAIModelGoo(UsmModel? model)
    {
        if (model != null)
        {
            Value = model;
        }
    }

    public override bool IsValid => Value != null;

    public override string TypeName => "StructAI USM";

    public override string TypeDescription => "Unified Structural Model (USM)";

    public override IGH_Goo Duplicate()
    {
        if (Value == null)
        {
            return new StructAIModelGoo(null);
        }
        string json = UsmSerializer.Serialize(Value);
        return new StructAIModelGoo(UsmSerializer.Deserialize(json));
    }

    public override string ToString()
    {
        if (Value == null)
        {
            return "Null StructAI USM";
        }
        return $"USM '{Value.Meta.Project}' ({Value.Nodes.Count}N/{Value.Members.Count}M/{Value.Areas.Count}A)";
    }

    public override bool CastFrom(object source)
    {
        if (source is UsmModel model)
        {
            Value = model;
            return true;
        }
        if (source is StructAIModelGoo other && other.Value != null)
        {
            string json = UsmSerializer.Serialize(other.Value);
            Value = UsmSerializer.Deserialize(json);
            return true;
        }
        return false;
    }

    public override bool CastTo<Q>(ref Q target)
    {
        if (Value != null && typeof(Q).IsAssignableFrom(typeof(UsmModel)))
        {
            target = (Q)(object)Value;
            return true;
        }
        if (Value != null && typeof(Q) == typeof(GH_String))
        {
            target = (Q)(object)new GH_String(UsmSerializer.Serialize(Value));
            return true;
        }
        return false;
    }
}
