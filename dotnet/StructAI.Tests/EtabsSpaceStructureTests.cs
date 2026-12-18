using StructAI.Core;
using StructAI.Etabs;
using Xunit;

namespace StructAI.Tests;

public class EtabsSpaceStructureTests
{
    [Fact]
    public void ComputeGridOrdinatesKeepsSmallClusteredGridAndDownsamplesLargeDenseMesh()
    {
        var regularNodes = new List<UsmNode>
        {
            new() { Id = "N1", Xyz = [0.0, 0.0, 0.0] },
            new() { Id = "N2", Xyz = [6.01, 0.0, 0.0] },
            new() { Id = "N3", Xyz = [12.0, 8.0, 0.0] },
            new() { Id = "N4", Xyz = [6.0, 8.02, 0.0] },
        };

        (double[] xs, double[] ys) = EtabsModelBuilder.ComputeGridOrdinates(regularNodes);
        Assert.Equal([0.0, 6.005, 12.0], xs);
        Assert.Equal([0.0, 8.01], ys);

        var denseNodes = Enumerable.Range(0, 30)
            .Select(i => new UsmNode { Id = $"D{i}", Xyz = [i * 1.6, i * 1.2, 0.0] })
            .ToList();

        (double[] dxs, double[] dys) = EtabsModelBuilder.ComputeGridOrdinates(denseNodes);
        Assert.Equal(7, dxs.Length);
        Assert.Equal(7, dys.Length);
        Assert.Equal(0.0, dxs[0], 4);
        Assert.Equal(46.4, dxs[^1], 4);
        Assert.Equal(0.0, dys[0], 4);
        Assert.Equal(34.8, dys[^1], 4);
    }

    [Fact]
    public void IsPurePinJointedSpaceTrussDistinguishesTrussesFromFramesAndShells()
    {
        var trussModel = new UsmModel
        {
            Nodes =
            [
                new() { Id = "N1", Xyz = [0.0, 0.0, 0.0] },
                new() { Id = "N2", Xyz = [3.0, 0.0, 2.0] },
            ],
            Members =
            [
                new() { Id = "M1", INode = "N1", JNode = "N2", SectionId = "P1", Role = "truss" },
                new()
                {
                    Id = "M2",
                    INode = "N1",
                    JNode = "N2",
                    SectionId = "P1",
                    Role = "brace",
                    ReleasesI = [false, false, false, false, true, true],
                    ReleasesJ = [false, false, false, false, true, true],
                },
            ],
        };
        Assert.True(EtabsModelBuilder.IsPurePinJointedSpaceTruss(trussModel));

        var frameModel = new UsmModel
        {
            Nodes = trussModel.Nodes,
            Members =
            [
                new() { Id = "B1", INode = "N1", JNode = "N2", SectionId = "P1", Role = "beam" },
            ],
        };
        Assert.False(EtabsModelBuilder.IsPurePinJointedSpaceTruss(frameModel));

        var slabModel = new UsmModel
        {
            Nodes = trussModel.Nodes,
            Members = trussModel.Members,
            Areas =
            [
                new() { Id = "A1", NodeIds = ["N1", "N2", "N1", "N2"], SectionId = "S1" },
            ],
        };
        Assert.False(EtabsModelBuilder.IsPurePinJointedSpaceTruss(slabModel));
    }
}
