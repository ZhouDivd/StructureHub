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

    /// <summary>
    /// Create a canonical 6-story, 3x3-bay C35/C30 shear-wall frame (6.0 m bays, 3.6 m stories)
    /// with 112 nodes, 240 frame members (96 columns, 144 beams), 24 perimeter shear walls, 54 slabs,
    /// DEAD + LIVE (3888 kN) + WIND_X (600 kN) patterns, and GB 50009 ULS/SLS combinations.
    /// </summary>
    public static UsmModel CreateSixStoryWallFrame(string project = "WallFrame_6Story_C35")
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

        var c35 = GbLibrary.Concrete("C35");
        var c30 = GbLibrary.Concrete("C30");
        model.Materials.AddRange(new[] { c35, c30 });

        model.Sections.AddRange(new[]
        {
            new UsmSection
            {
                Id = "COL_600x600",
                Shape = "rect",
                Dims = new Dictionary<string, double> { ["h"] = 0.60, ["b"] = 0.60 },
                MaterialId = c35.Id,
            },
            new UsmSection
            {
                Id = "BEAM_300x600",
                Shape = "rect",
                Dims = new Dictionary<string, double> { ["h"] = 0.60, ["b"] = 0.30 },
                MaterialId = c30.Id,
            },
            new UsmSection
            {
                Id = "SLAB_120",
                Shape = "slab",
                Dims = new Dictionary<string, double> { ["thickness"] = 0.12 },
                MaterialId = c30.Id,
            },
            new UsmSection
            {
                Id = "WALL_250",
                Shape = "wall",
                Dims = new Dictionary<string, double> { ["thickness"] = 0.25 },
                MaterialId = c35.Id,
            },
        });

        double[] xs = { 0.0, 6.0, 12.0, 18.0 };
        double[] ys = { 0.0, 6.0, 12.0, 18.0 };
        double[] zs = { 0.0, 3.6, 7.2, 10.8, 14.4, 18.0, 21.6 };

        string NodeId(int iz, int ix, int iy) => $"N_{iz}_{ix}_{iy}";
        var nodeMap = new Dictionary<string, double[]>();

        for (int iz = 0; iz < zs.Length; iz++)
        {
            bool isBase = iz == 0;
            string storyTag = isBase ? "BASE" : $"STORY{iz}";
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

        // Columns (96 = 6 stories x 4 x 4 grid)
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
                        SectionId = "COL_600x600",
                        Role = "column",
                        LocalAxes = LocalAxesCalculator.ComputeCsiAxes(nodeMap[iId], nodeMap[jId]),
                        Group = $"STORY{iz + 1}",
                    });
                }
            }
        }

        // Beams along X (72 = 6 elevated levels x 3 X-bays x 4 Y-lines)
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

        // Beams along Y (72 = 6 elevated levels x 4 X-lines x 3 Y-bays)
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

        // 4 symmetric perimeter shear walls in middle bay of each facade across 6 stories (24 wall areas)
        for (int iz = 0; iz < zs.Length - 1; iz++)
        {
            model.Areas.Add(new UsmArea
            {
                Id = $"W_X0_{iz + 1}",
                NodeIds = new List<string> { NodeId(iz, 0, 1), NodeId(iz, 0, 2), NodeId(iz + 1, 0, 2), NodeId(iz + 1, 0, 1) },
                Type = "wall",
                Thickness = 0.25,
                MaterialId = c35.Id,
                SectionId = "WALL_250",
            });
            model.Areas.Add(new UsmArea
            {
                Id = $"W_X3_{iz + 1}",
                NodeIds = new List<string> { NodeId(iz, 3, 1), NodeId(iz, 3, 2), NodeId(iz + 1, 3, 2), NodeId(iz + 1, 3, 1) },
                Type = "wall",
                Thickness = 0.25,
                MaterialId = c35.Id,
                SectionId = "WALL_250",
            });
            model.Areas.Add(new UsmArea
            {
                Id = $"W_Y0_{iz + 1}",
                NodeIds = new List<string> { NodeId(iz, 1, 0), NodeId(iz, 2, 0), NodeId(iz + 1, 2, 0), NodeId(iz + 1, 1, 0) },
                Type = "wall",
                Thickness = 0.25,
                MaterialId = c35.Id,
                SectionId = "WALL_250",
            });
            model.Areas.Add(new UsmArea
            {
                Id = $"W_Y3_{iz + 1}",
                NodeIds = new List<string> { NodeId(iz, 1, 3), NodeId(iz, 2, 3), NodeId(iz + 1, 2, 3), NodeId(iz + 1, 1, 3) },
                Type = "wall",
                Thickness = 0.25,
                MaterialId = c35.Id,
                SectionId = "WALL_250",
            });
        }

        // Slabs (54 = 6 elevated levels x 3 x 3 bays)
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

        model.LoadPatterns.AddRange(new[]
        {
            new UsmLoadPattern { Id = "DEAD", Type = "dead", SelfWeightFactor = 1.0 },
            new UsmLoadPattern { Id = "LIVE", Type = "live", SelfWeightFactor = 0.0 },
            new UsmLoadPattern { Id = "WIND_X", Type = "wind", SelfWeightFactor = 0.0 },
        });

        // Lateral WIND_X point loads (6 stories x 4 Y-lines x 25.0 kN = 600.0 kN)
        for (int iz = 1; iz < zs.Length; iz++)
        {
            for (int iy = 0; iy < ys.Length; iy++)
            {
                model.Loads.Point.Add(new PointLoad
                {
                    NodeId = NodeId(iz, 0, iy),
                    Pattern = "WIND_X",
                    Forces = new[] { 25.0, 0.0, 0.0, 0.0, 0.0, 0.0 },
                });
            }
        }

        model.Combinations.AddRange(GbLibrary.GenerateGb50009Combos("DEAD", "LIVE", "WIND_X"));

        UsmValidator.AssertValid(model);
        return model;
    }

    /// <summary>
    /// Create a canonical 10x10 square-on-square offset pyramid Q355 space truss grid (20 m x 20 m, depth 1.5 m)
    /// with 221 nodes (121 top, 100 bottom), 800 truss members (M2/M3 released at both ends), 40 perimeter pinned supports,
    /// DEAD (nodal -2.0 kN + self-weight) + LIVE (nodal -2.0 kN = -242 kN), and GB 50009 combinations.
    /// </summary>
    public static UsmModel CreateTenByTenSpaceGrid(string project = "Grid_10x10_Q355")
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

        var q355 = GbLibrary.Steel("Q355");
        model.Materials.Add(q355);

        model.Sections.AddRange(new[]
        {
            new UsmSection
            {
                Id = "P108x8",
                Shape = "pipe",
                Dims = new Dictionary<string, double> { ["od"] = 0.108, ["tw"] = 0.008 },
                MaterialId = q355.Id,
            },
            new UsmSection
            {
                Id = "P89x6",
                Shape = "pipe",
                Dims = new Dictionary<string, double> { ["od"] = 0.089, ["tw"] = 0.006 },
                MaterialId = q355.Id,
            },
            new UsmSection
            {
                Id = "P76x5",
                Shape = "pipe",
                Dims = new Dictionary<string, double> { ["od"] = 0.076, ["tw"] = 0.005 },
                MaterialId = q355.Id,
            },
        });

        const int nx = 10;
        const int ny = 10;
        const double module = 2.0;
        const double depth = 1.5;

        string TopId(int ix, int iy) => $"NT_{ix}_{iy}";
        string BotId(int ix, int iy) => $"NB_{ix}_{iy}";
        var nodeMap = new Dictionary<string, double[]>();

        // Top chord nodes: 11 x 11 = 121 at Z = 1.5
        for (int ix = 0; ix <= nx; ix++)
        {
            for (int iy = 0; iy <= ny; iy++)
            {
                bool isPerimeter = ix == 0 || ix == nx || iy == 0 || iy == ny;
                string id = TopId(ix, iy);
                double[] xyz = { ix * module, iy * module, depth };
                nodeMap[id] = xyz;
                model.Nodes.Add(new UsmNode
                {
                    Id = id,
                    Xyz = xyz,
                    Restraint = isPerimeter
                        ? new[] { true, true, true, false, false, false }
                        : new[] { false, false, false, false, false, false },
                    Tags = isPerimeter ? new List<string> { "TOP", "SUPPORT" } : new List<string> { "TOP" },
                });
            }
        }

        // Bottom chord nodes: 10 x 10 = 100 at Z = 0.0 (offset by module/2)
        for (int ix = 0; ix < nx; ix++)
        {
            for (int iy = 0; iy < ny; iy++)
            {
                string id = BotId(ix, iy);
                double[] xyz = { (ix + 0.5) * module, (iy + 0.5) * module, 0.0 };
                nodeMap[id] = xyz;
                model.Nodes.Add(new UsmNode
                {
                    Id = id,
                    Xyz = xyz,
                    Restraint = new[] { false, false, false, false, false, false },
                    Tags = new List<string> { "BOTTOM" },
                });
            }
        }

        bool[] TrussRel() => new[] { false, false, false, false, true, true };

        // Top chords X (110)
        for (int iy = 0; iy <= ny; iy++)
        {
            for (int ix = 0; ix < nx; ix++)
            {
                string iId = TopId(ix, iy);
                string jId = TopId(ix + 1, iy);
                model.Members.Add(new UsmMember
                {
                    Id = $"TX_{ix}_{iy}",
                    INode = iId,
                    JNode = jId,
                    SectionId = "P108x8",
                    Role = "truss",
                    LocalAxes = LocalAxesCalculator.ComputeCsiAxes(nodeMap[iId], nodeMap[jId]),
                    ReleasesI = TrussRel(),
                    ReleasesJ = TrussRel(),
                    Group = "TOP_CHORD",
                });
            }
        }

        // Top chords Y (110)
        for (int ix = 0; ix <= nx; ix++)
        {
            for (int iy = 0; iy < ny; iy++)
            {
                string iId = TopId(ix, iy);
                string jId = TopId(ix, iy + 1);
                model.Members.Add(new UsmMember
                {
                    Id = $"TY_{ix}_{iy}",
                    INode = iId,
                    JNode = jId,
                    SectionId = "P108x8",
                    Role = "truss",
                    LocalAxes = LocalAxesCalculator.ComputeCsiAxes(nodeMap[iId], nodeMap[jId]),
                    ReleasesI = TrussRel(),
                    ReleasesJ = TrussRel(),
                    Group = "TOP_CHORD",
                });
            }
        }

        // Bottom chords X (90)
        for (int iy = 0; iy < ny; iy++)
        {
            for (int ix = 0; ix < nx - 1; ix++)
            {
                string iId = BotId(ix, iy);
                string jId = BotId(ix + 1, iy);
                model.Members.Add(new UsmMember
                {
                    Id = $"BX_{ix}_{iy}",
                    INode = iId,
                    JNode = jId,
                    SectionId = "P89x6",
                    Role = "truss",
                    LocalAxes = LocalAxesCalculator.ComputeCsiAxes(nodeMap[iId], nodeMap[jId]),
                    ReleasesI = TrussRel(),
                    ReleasesJ = TrussRel(),
                    Group = "BOT_CHORD",
                });
            }
        }

        // Bottom chords Y (90)
        for (int ix = 0; ix < nx; ix++)
        {
            for (int iy = 0; iy < ny - 1; iy++)
            {
                string iId = BotId(ix, iy);
                string jId = BotId(ix, iy + 1);
                model.Members.Add(new UsmMember
                {
                    Id = $"BY_{ix}_{iy}",
                    INode = iId,
                    JNode = jId,
                    SectionId = "P89x6",
                    Role = "truss",
                    LocalAxes = LocalAxesCalculator.ComputeCsiAxes(nodeMap[iId], nodeMap[jId]),
                    ReleasesI = TrussRel(),
                    ReleasesJ = TrussRel(),
                    Group = "BOT_CHORD",
                });
            }
        }

        // Web diagonals (100 * 4 = 400)
        for (int ix = 0; ix < nx; ix++)
        {
            for (int iy = 0; iy < ny; iy++)
            {
                string bId = BotId(ix, iy);
                (int tx, int ty)[] corners =
                {
                    (ix, iy),
                    (ix + 1, iy),
                    (ix + 1, iy + 1),
                    (ix, iy + 1),
                };
                for (int k = 0; k < corners.Length; k++)
                {
                    string tId = TopId(corners[k].tx, corners[k].ty);
                    model.Members.Add(new UsmMember
                    {
                        Id = $"W_{ix}_{iy}_{k}",
                        INode = bId,
                        JNode = tId,
                        SectionId = "P76x5",
                        Role = "truss",
                        LocalAxes = LocalAxesCalculator.ComputeCsiAxes(nodeMap[bId], nodeMap[tId]),
                        ReleasesI = TrussRel(),
                        ReleasesJ = TrussRel(),
                        Group = "WEB",
                    });
                }
            }
        }

        model.LoadPatterns.AddRange(new[]
        {
            new UsmLoadPattern { Id = "DEAD", Type = "dead", SelfWeightFactor = 1.0 },
            new UsmLoadPattern { Id = "LIVE", Type = "live", SelfWeightFactor = 0.0 },
        });

        for (int ix = 0; ix <= nx; ix++)
        {
            for (int iy = 0; iy <= ny; iy++)
            {
                string tId = TopId(ix, iy);
                model.Loads.Point.Add(new PointLoad
                {
                    NodeId = tId,
                    Pattern = "DEAD",
                    Forces = new[] { 0.0, 0.0, -2.0, 0.0, 0.0, 0.0 },
                });
                model.Loads.Point.Add(new PointLoad
                {
                    NodeId = tId,
                    Pattern = "LIVE",
                    Forces = new[] { 0.0, 0.0, -2.0, 0.0, 0.0, 0.0 },
                });
            }
        }

        model.Combinations.AddRange(GbLibrary.GenerateGb50009Combos("DEAD", "LIVE", null));

        UsmValidator.AssertValid(model);
        return model;
    }
}
