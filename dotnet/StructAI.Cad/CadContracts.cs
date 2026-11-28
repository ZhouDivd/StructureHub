using System.Text.Json.Serialization;

namespace StructAI.Cad;

public sealed class CadInspectReport
{
    [JsonPropertyName("ok")]
    public bool Ok { get; set; } = true;

    [JsonPropertyName("source_file")]
    public string SourceFile { get; set; } = string.Empty;

    [JsonPropertyName("format")]
    public string Format { get; set; } = string.Empty;

    [JsonPropertyName("detected_ins_units")]
    public string DetectedInsUnits { get; set; } = "Unitless";

    [JsonPropertyName("applied_scale_to_meters")]
    public double AppliedScaleToMeters { get; set; } = 0.001;

    [JsonPropertyName("layers")]
    public List<CadLayerSummary> Layers { get; set; } = new();

    [JsonPropertyName("lines")]
    public List<CadLineRecord> Lines { get; set; } = new();

    [JsonPropertyName("closed_polygons")]
    public List<CadClosedPolygonRecord> ClosedPolygons { get; set; } = new();

    [JsonPropertyName("texts")]
    public List<CadTextRecord> Texts { get; set; } = new();

    [JsonPropertyName("points")]
    public List<CadPointRecord> Points { get; set; } = new();

    [JsonPropertyName("warnings")]
    public List<string> Warnings { get; set; } = new();
}

public sealed class CadLayerSummary
{
    [JsonPropertyName("name")]
    public string Name { get; set; } = string.Empty;

    [JsonPropertyName("visible")]
    public bool Visible { get; set; } = true;

    [JsonPropertyName("line_count")]
    public int LineCount { get; set; }

    [JsonPropertyName("closed_polygon_count")]
    public int ClosedPolygonCount { get; set; }

    [JsonPropertyName("text_count")]
    public int TextCount { get; set; }

    [JsonPropertyName("point_count")]
    public int PointCount { get; set; }
}

public sealed class CadLineRecord
{
    [JsonPropertyName("layer")]
    public string Layer { get; set; } = string.Empty;

    [JsonPropertyName("start")]
    public double[] Start { get; set; } = new double[3];

    [JsonPropertyName("end")]
    public double[] End { get; set; } = new double[3];
}

public sealed class CadClosedPolygonRecord
{
    [JsonPropertyName("layer")]
    public string Layer { get; set; } = string.Empty;

    [JsonPropertyName("vertices")]
    public List<double[]> Vertices { get; set; } = new();

    [JsonPropertyName("centroid")]
    public double[] Centroid { get; set; } = new double[3];

    [JsonPropertyName("width_m")]
    public double WidthM { get; set; }

    [JsonPropertyName("depth_m")]
    public double DepthM { get; set; }
}

public sealed class CadTextRecord
{
    [JsonPropertyName("layer")]
    public string Layer { get; set; } = string.Empty;

    [JsonPropertyName("text")]
    public string Text { get; set; } = string.Empty;

    [JsonPropertyName("position")]
    public double[] Position { get; set; } = new double[3];
}

public sealed class CadPointRecord
{
    [JsonPropertyName("layer")]
    public string Layer { get; set; } = string.Empty;

    [JsonPropertyName("position")]
    public double[] Position { get; set; } = new double[3];
}

public sealed class CadConversionMapping
{
    [JsonPropertyName("project_name")]
    public string? ProjectName { get; set; }

    [JsonPropertyName("unit")]
    public string? Unit { get; set; }

    [JsonPropertyName("elevation_m")]
    public double? ElevationM { get; set; }

    [JsonPropertyName("story_height_m")]
    public double? StoryHeightM { get; set; }

    [JsonPropertyName("ignore_unmapped_layers")]
    public bool IgnoreUnmappedLayers { get; set; }

    [JsonPropertyName("extend_beam_ends_m")]
    public double? ExtendBeamEndsM { get; set; }

    [JsonPropertyName("align_beams_to_column_axes")]
    public bool? AlignBeamsToColumnAxes { get; set; }

    [JsonPropertyName("split_intersections")]
    public bool? SplitIntersections { get; set; }

    [JsonPropertyName("section_aliases")]
    public Dictionary<string, string> SectionAliases { get; set; } = new(StringComparer.OrdinalIgnoreCase);

    [JsonPropertyName("layers")]
    public Dictionary<string, CadLayerRule> Layers { get; set; } = new(StringComparer.OrdinalIgnoreCase);
}

public sealed class CadLayerRule
{
    [JsonPropertyName("skip")]
    public bool Skip { get; set; }

    [JsonPropertyName("role")]
    public string? Role { get; set; }

    [JsonPropertyName("section")]
    public string? Section { get; set; }

    [JsonPropertyName("material")]
    public string? Material { get; set; }

    [JsonPropertyName("thickness_m")]
    public double? ThicknessM { get; set; }

    [JsonPropertyName("beta")]
    public double? Beta { get; set; }

    [JsonPropertyName("release")]
    public string? Release { get; set; }

    [JsonPropertyName("restraint")]
    public string? Restraint { get; set; }

    [JsonPropertyName("elevation_m")]
    public double? ElevationM { get; set; }

    [JsonPropertyName("column_height_m")]
    public double? ColumnHeightM { get; set; }

    [JsonPropertyName("detect_closed_columns")]
    public bool? DetectClosedColumns { get; set; }

    [JsonPropertyName("double_line_beams")]
    public bool DoubleLineBeams { get; set; }

    [JsonPropertyName("is_hinge_marker")]
    public bool IsHingeMarker { get; set; }

    [JsonPropertyName("is_leader")]
    public bool IsLeader { get; set; }
}

public sealed class CadConvertOptions
{
    public string? ProjectName { get; set; }
    public string UnitOverride { get; set; } = "auto";
    public bool IncludeHidden { get; set; }
    public double ElevationM { get; set; }
    public double StoryHeightM { get; set; } = 3.6;
    public bool SplitIntersections { get; set; }
    public bool DetectColumnPolygons { get; set; } = true;
    public bool MatchNearestSectionText { get; set; } = true;
    public double TextSearchRadiusM { get; set; } = 2.0;
    public double ExtendBeamEndsToleranceM { get; set; }
    public bool AlignBeamsToColumnAxes { get; set; } = true;
    public double NodeMergeToleranceM { get; set; } = 1.0e-3;
    public CadConversionMapping? Mapping { get; set; }
}

public sealed class CadConvertReport
{
    [JsonPropertyName("ok")]
    public bool Ok { get; set; } = true;

    [JsonPropertyName("source_file")]
    public string SourceFile { get; set; } = string.Empty;

    [JsonPropertyName("output_3dm")]
    public string? Output3dm { get; set; }

    [JsonPropertyName("output_usm")]
    public string? OutputUsm { get; set; }

    [JsonPropertyName("applied_scale_to_meters")]
    public double AppliedScaleToMeters { get; set; }

    [JsonPropertyName("node_count")]
    public int NodeCount { get; set; }

    [JsonPropertyName("member_count")]
    public int MemberCount { get; set; }

    [JsonPropertyName("area_count")]
    public int AreaCount { get; set; }

    [JsonPropertyName("matched_text_sections")]
    public int MatchedTextSections { get; set; }

    [JsonPropertyName("column_polygons_extruded")]
    public int ColumnPolygonsExtruded { get; set; }

    [JsonPropertyName("warnings")]
    public List<string> Warnings { get; set; } = new();
}
