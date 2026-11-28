using System.Text.Json.Serialization;

namespace StructAI.Yjk;

public sealed class YdbExportOptions
{
    public double DefaultStoryHeightM { get; set; } = 3.6;
    public double ElevationToleranceM { get; set; } = 0.05;
    public bool WriteMaterialProperties { get; set; } = true;
}

public sealed class YdbExportReport
{
    [JsonPropertyName("ok")]
    public bool Ok { get; set; } = true;

    [JsonPropertyName("input_usm")]
    public string? InputUsm { get; set; }

    [JsonPropertyName("output_ydb")]
    public string OutputYdb { get; set; } = string.Empty;

    [JsonPropertyName("story_count")]
    public int StoryCount { get; set; }

    [JsonPropertyName("joint_count")]
    public int JointCount { get; set; }

    [JsonPropertyName("column_count")]
    public int ColumnCount { get; set; }

    [JsonPropertyName("beam_count")]
    public int BeamCount { get; set; }

    [JsonPropertyName("brace_count")]
    public int BraceCount { get; set; }

    [JsonPropertyName("wall_count")]
    public int WallCount { get; set; }

    [JsonPropertyName("slab_count")]
    public int SlabCount { get; set; }

    [JsonPropertyName("section_count")]
    public int SectionCount { get; set; }

    [JsonPropertyName("release_count")]
    public int ReleaseCount { get; set; }

    [JsonPropertyName("warnings")]
    public List<string> Warnings { get; set; } = new();
}
