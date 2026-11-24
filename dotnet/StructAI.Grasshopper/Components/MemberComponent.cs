using System.Drawing;
using System.Globalization;
using Grasshopper.Kernel;
using Rhino.Geometry;
using StructAI.Core;
using StructAI.Grasshopper.Types;

namespace StructAI.Grasshopper.Components;

/// <summary>
/// Grasshopper component converting Rhino line/polyline curves into StructAI structural member payloads.
/// </summary>
public sealed class MemberComponent : GH_Component
{
    public MemberComponent()
        : base(
            "StructAI Member",
            "Member",
            "Create StructAI line member elements from curves",
            "StructAI",
            "1. Elements")
    {
    }

    public override GH_Exposure Exposure => GH_Exposure.primary;

    public override Guid ComponentGuid => new("7F3B5D91-2E6A-4A84-9C12-0A4D81F9B101");

    protected override Bitmap Icon => IconFactory.Create("MEM", Color.FromArgb(30, 90, 200));

    protected override void RegisterInputParams(GH_InputParamManager pManager)
    {
        pManager.AddCurveParameter("Curve", "Curve", "Line or polyline curve representing structural member(s)", GH_ParamAccess.item);
        pManager.AddTextParameter("Role", "Role", "Member role (beam, column, brace, truss)", GH_ParamAccess.item, "");
        pManager.AddTextParameter("Section", "Section", "Section ID (e.g. BEAM_300x600, H400x200x8x12)", GH_ParamAccess.item, "");
        pManager.AddTextParameter("Material", "Material", "Material grade (e.g. C30, Q355)", GH_ParamAccess.item, "");
        pManager.AddTextParameter("Release", "Release", "End release specification (e.g. pin, i:M2M3;j:M2M3)", GH_ParamAccess.item, "");
        pManager.AddNumberParameter("Beta", "Beta", "Cross-section orientation angle in degrees", GH_ParamAccess.item, 0.0);
        pManager.AddTextParameter("Loads", "Loads", "Semicolon-separated line loads (e.g. DEAD:12@gravity;LIVE:5@gravity)", GH_ParamAccess.item, "");
        pManager.AddTextParameter("Group", "Group", "Optional member group tag", GH_ParamAccess.item, "");
    }

    protected override void RegisterOutputParams(GH_OutputParamManager pManager)
    {
        pManager.AddGenericParameter("Elements", "Elements", "StructAI member element payloads", GH_ParamAccess.list);
    }

    protected override void SolveInstance(IGH_DataAccess DA)
    {
        Curve? curve = null;
        if (!DA.GetData(0, ref curve) || curve == null)
        {
            return;
        }

        string role = string.Empty;
        string section = string.Empty;
        string material = string.Empty;
        string release = string.Empty;
        double beta = 0.0;
        string loads = string.Empty;
        string group = string.Empty;

        DA.GetData(1, ref role);
        DA.GetData(2, ref section);
        DA.GetData(3, ref material);
        DA.GetData(4, ref release);
        DA.GetData(5, ref beta);
        DA.GetData(6, ref loads);
        DA.GetData(7, ref group);

        var segments = ExtractSegments(curve);
        if (segments.Count == 0)
        {
            AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, "Curve must be a LineCurve, Polyline, or linear curve.");
            return;
        }

        string normalizedRole = role.Trim();
        string layerName = normalizedRole.ToLowerInvariant() switch
        {
            "column" => "StructAI::Columns",
            "brace" => "StructAI::Braces",
            "truss" => "StructAI::Truss",
            _ => "StructAI::Beams",
        };

        var results = new List<StructAIElementGoo>(segments.Count);
        foreach (Line seg in segments)
        {
            var ut = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            if (!string.IsNullOrWhiteSpace(normalizedRole))
            {
                ut["str.role"] = normalizedRole;
            }
            if (!string.IsNullOrWhiteSpace(section))
            {
                ut["str.section"] = section.Trim();
            }
            if (!string.IsNullOrWhiteSpace(material))
            {
                ut["str.material"] = material.Trim();
            }
            if (!string.IsNullOrWhiteSpace(release))
            {
                ut["str.release"] = release.Trim();
            }
            if (Math.Abs(beta) > 1.0e-12)
            {
                ut["str.beta"] = beta.ToString(CultureInfo.InvariantCulture);
            }
            if (!string.IsNullOrWhiteSpace(group))
            {
                ut["str.group"] = group.Trim();
            }
            ParametricBuilders.ApplyMultiLoadString(ut, loads);

            var rawLine = new RawLineElement(
                new[] { seg.FromX, seg.FromY, seg.FromZ },
                new[] { seg.ToX, seg.ToY, seg.ToZ },
                ut,
                layerName);

            results.Add(new StructAIElementGoo(new StructAIElementPayload
            {
                Line = rawLine,
                PreviewLine = seg,
            }));
        }

        DA.SetDataList(0, results);
    }

    private static List<Line> ExtractSegments(Curve curve)
    {
        var segments = new List<Line>();
        if (curve is LineCurve lc)
        {
            segments.Add(lc.Line);
            return segments;
        }

        if (curve.TryGetPolyline(out Polyline pl) && pl.SegmentCount > 0)
        {
            for (int i = 0; i < pl.SegmentCount; i++)
            {
                segments.Add(pl.SegmentAt(i));
            }
            return segments;
        }

        if (curve.IsLinear(1.0e-6))
        {
            segments.Add(new Line(curve.PointAtStart, curve.PointAtEnd));
        }

        return segments;
    }
}
