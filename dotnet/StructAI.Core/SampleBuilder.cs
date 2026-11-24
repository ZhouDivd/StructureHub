namespace StructAI.Core;

/// <summary>
/// Builders for canonical structural benchmark models.
/// </summary>
public static class SampleBuilder
{
    /// <summary>
    /// Create a canonical 3-story, 2x2-bay C30 RC frame (6.0 m bays, 3.6 m stories)
    /// with 36 nodes, 63 members (27 500x500 columns, 36 300x600 beams), 12 120mm slabs,
    /// DEAD + LIVE + WIND_X patterns, and GB 50009 ULS/SLS combinations.
    /// </summary>
    public static UsmModel CreateThreeStoryRcFrame(string project = "Frame_3Story_C30")
    {
        var model = new UsmModel
        {
            Meta = new UsmMeta
            {
                UsmVersion = "0.1",
                Project = project,
                Units = "kN_m_C",
                Source = "csharp-sample-builder",
                CreatedBy = "StructAI.Core",
            },
        };

        var c30 = GbLibrary.Concrete("C30");
        model.Materials.Add(c30);

        model.Sections.Add(new UsmSection
        {
            Id = "COL_500x500",
            Shape = "rect",
            Dims = new Dictionary<string, double> { ["h"] = 0.50, ["b"] = 0.50 },
            MaterialId = c30.Id,
        });
        model.Sections.Add(new UsmSection
        {
            Id = "BEAM_300x600",
            Shape = "rect",
            Dims = new Dictionary<string, double> { ["h"] = 0.60, ["b"] = 0.30 },
            MaterialId = c30.Id,
        });
        model.Sections.Add(new UsmSection
        {
            Id = "SLAB_120",
            Shape = "slab",
            Dims = new Dictionary<string, double> { ["thickness"] = 0.12 },
            MaterialId = c30.Id,
        });

        double[] xs = { 0.0, 6.0, 12.0 };
        double[] ys = { 0.0, 6.0, 12.0 };
        double[] zs = { 0.0, 3.6, 7.2, 10.8 };

        string NodeId(int iz, int ix, int iy) => $"N_{iz}_{ix}_{iy}";
        var nodeMap = new Dictionary<string, double[]>();

        for (int iz = 0; iz < zs.Length; iz++)
        {
            bool isBase = iz == 0;
            string storyTag = iz == 0 ? "BASE" : $"STORY{iz}";
            for (int ix = 0; ix < xs.Length; ix++)
            {
                for (int iy = 0; iy < ys.Length; iy++)
                {
                    string id = NodeId(iz, ix, iy);
                    double[] xyz = { xs[ix], ys[iy], zs[iz] };
                    nodeMap[id] = xyz;
                    model.Nodes.Add(new UsmNode
                    {
                        Id = id,
                        Xyz = xyz,
                        Restraint = isBase
                            ? new[] { true, true, true, true, true, true }
                            : new[] { false, false, false, false, false, false },
                        Tags = new List<string> { storyTag },
                    });
                }
            }
        }

        // Columns (27 = 3 stories x 3 x 3 grid)
        for (int iz = 0; iz < zs.Length - 1; iz++)
        {
            for (int ix = 0; ix < xs.Length; ix++)
            {
                for (int iy = 0; iy < ys.Length; iy++)
                {
                    string iId = NodeId(iz, ix, iy);
                    string jId = NodeId(iz + 1, ix, iy);
                    model.Members.Add(new UsmMember
                    {
                        Id = $"C_{iz + 1}_{ix}_{iy}",
                        INode = iId,
                        JNode = jId,
                        SectionId = "COL_500x500",
                        Role = "column",
                        LocalAxes = LocalAxesCalculator.ComputeCsiAxes(nodeMap[iId], nodeMap[jId]),
                        Group = $"STORY{iz + 1}",
                    });
                }
            }
        }

        // Beams along X (18 = 3 elevated levels x 2 X-bays x 3 Y-lines)
        for (int iz = 1; iz < zs.Length; iz++)
        {
            for (int iy = 0; iy < ys.Length; iy++)
            {
                for (int ix = 0; ix < xs.Length - 1; ix++)
                {
                    string iId = NodeId(iz, ix, iy);
                    string jId = NodeId(iz, ix + 1, iy);
                    model.Members.Add(new UsmMember
                    {
                        Id = $"BX_{iz}_{ix}_{iy}",
                        INode = iId,
                        JNode = jId,
                        SectionId = "BEAM_300x600",
                        Role = "beam",
                        LocalAxes = LocalAxesCalculator.ComputeCsiAxes(nodeMap[iId], nodeMap[jId]),
                        Group = $"STORY{iz}",
                    });
                }
            }
        }

        // Beams along Y (18 = 3 elevated levels x 3 X-lines x 2 Y-bays)
        for (int iz = 1; iz < zs.Length; iz++)
        {
            for (int ix = 0; ix < xs.Length; ix++)
            {
                for (int iy = 0; iy < ys.Length - 1; iy++)
                {
                    string iId = NodeId(iz, ix, iy);
                    string jId = NodeId(iz, ix, iy + 1);
                    model.Members.Add(new UsmMember
                    {
                        Id = $"BY_{iz}_{ix}_{iy}",
                        INode = iId,
                        JNode = jId,
                        SectionId = "BEAM_300x600",
                        Role = "beam",
                        LocalAxes = LocalAxesCalculator.ComputeCsiAxes(nodeMap[iId], nodeMap[jId]),
                        Group = $"STORY{iz}",
                    });
                }
            }
        }

        // Slabs (12 = 3 elevated levels x 2 x 2 bays)
        for (int iz = 1; iz < zs.Length; iz++)
        {
            for (int ix = 0; ix < xs.Length - 1; ix++)
            {
                for (int iy = 0; iy < ys.Length - 1; iy++)
                {
                    string areaId = $"S_{iz}_{ix}_{iy}";
                    model.Areas.Add(new UsmArea
                    {
                        Id = areaId,
                        NodeIds = new List<string>
                        {
                            NodeId(iz, ix, iy),
                            NodeId(iz, ix + 1, iy),
                            NodeId(iz, ix + 1, iy + 1),
                            NodeId(iz, ix, iy + 1),
                        },
                        Type = "slab",
                        Thickness = 0.12,
                        MaterialId = c30.Id,
                        SectionId = "SLAB_120",
                    });

                    model.Loads.Area.Add(new AreaLoad
                    {
                        AreaId = areaId,
                        Pattern = "DEAD",
                        Direction = "gravity",
                        Value = 1.5,
                    });
                    model.Loads.Area.Add(new AreaLoad
                    {
                        AreaId = areaId,
                        Pattern = "LIVE",
                        Direction = "gravity",
                        Value = 2.0,
                    });
                }
            }
        }

        // Load patterns
        model.LoadPatterns.AddRange(new[]
        {
            new UsmLoadPattern { Id = "DEAD", Type = "dead", SelfWeightFactor = 1.0 },
            new UsmLoadPattern { Id = "LIVE", Type = "live", SelfWeightFactor = 0.0 },
            new UsmLoadPattern { Id = "WIND_X", Type = "wind", SelfWeightFactor = 0.0 },
        });

        // Lateral WIND_X point loads (9 windward nodes: X=0 across 3 stories x 3 Y-lines = 9 * 20 = 180 kN)
        for (int iz = 1; iz < zs.Length; iz++)
        {
            for (int iy = 0; iy < ys.Length; iy++)
            {
                model.Loads.Point.Add(new PointLoad
                {
                    NodeId = NodeId(iz, 0, iy),
                    Pattern = "WIND_X",
                    Forces = new[] { 20.0, 0.0, 0.0, 0.0, 0.0, 0.0 },
                });
            }
        }

        model.Combinations.AddRange(GbLibrary.GenerateGb50009Combos("DEAD", "LIVE", "WIND_X"));

        UsmValidator.AssertValid(model);
        return model;
    }
}
