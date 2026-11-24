using System.Text.Json;
using StructAI.Core;
using Xunit;

namespace StructAI.Tests;

public class UsmSerializerTests
{
    [Fact]
    public void SerializeUsesExactSnakeCaseSchemaFieldNames()
    {
        var model = SampleBuilder.CreateThreeStoryRcFrame("TestProject");
        string json = UsmSerializer.Serialize(model);
        using var doc = JsonDocument.Parse(json);
        var root = doc.RootElement;

        Assert.True(root.TryGetProperty("meta", out var meta));
        Assert.Equal("0.1", meta.GetProperty("usm_version").GetString());
        Assert.Equal("kN_m_C", meta.GetProperty("units").GetString());
        Assert.True(root.TryGetProperty("load_patterns", out _));
        Assert.True(root.TryGetProperty("loads", out _));
        Assert.True(root.TryGetProperty("combinations", out _));
        Assert.True(root.TryGetProperty("results", out var res));
        Assert.Equal(JsonValueKind.Null, res.ValueKind);
    }

    [Fact]
    public void SaveAndLoadRoundTripPreservesCountsAndValues()
    {
        var original = SampleBuilder.CreateThreeStoryRcFrame("RoundTripTest");
        string tempFile = Path.Combine(Path.GetTempPath(), $"structai_rt_{Guid.NewGuid():N}.json");
        try
        {
            UsmSerializer.Save(original, tempFile);
            var loaded = UsmSerializer.Load(tempFile);

            Assert.Equal("RoundTripTest", loaded.Meta.Project);
            Assert.Equal(original.Nodes.Count, loaded.Nodes.Count);
            Assert.Equal(original.Members.Count, loaded.Members.Count);
            Assert.Equal(original.Areas.Count, loaded.Areas.Count);
            Assert.Equal(original.Combinations.Count, loaded.Combinations.Count);
            Assert.Empty(UsmValidator.Validate(loaded));
        }
        finally
        {
            if (File.Exists(tempFile))
            {
                File.Delete(tempFile);
            }
        }
    }

    [Fact]
    public void GbLibraryProvidesExpectedConcreteAndSteelProperties()
    {
        var c30 = GbLibrary.Concrete("c30");
        Assert.Equal("C30", c30.Id);
        Assert.Equal(3.00e7, c30.E);
        Assert.Equal(14.3e3, c30.Fc);
        Assert.Equal(25.0, c30.Density);

        var q355 = GbLibrary.Steel("Q355");
        Assert.Equal("Q355", q355.Grade);
        Assert.Equal(2.06e8, q355.E);
        Assert.Equal(355.0e3, q355.Fy);
        Assert.Equal(78.5, q355.Density);
    }

    [Fact]
    public void GbLibraryThrowsOnUnsupportedGrades()
    {
        Assert.Throws<ArgumentException>(() => GbLibrary.Concrete("C999"));
        Assert.Throws<ArgumentException>(() => GbLibrary.Steel("Q999"));
    }

    [Fact]
    public void GbCombosIncludeGravityAndWindCombinations()
    {
        var withoutWind = GbLibrary.GenerateGb50009Combos();
        Assert.Equal(2, withoutWind.Count);

        var withWind = GbLibrary.GenerateGb50009Combos("DEAD", "LIVE", "WIND_X");
        Assert.Equal(7, withWind.Count);
        Assert.Contains(withWind, c => c.Id == "ULS_1.3D_1.05L_1.5W");
    }
}
