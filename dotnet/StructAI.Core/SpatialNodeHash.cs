namespace StructAI.Core;

public interface ISpatialIndex
{
    void Insert(int id, double x, double y, double z);
    int? FindNearestWithin(double x, double y, double z, double tolerance);
}

/// <summary>
/// Pure-C# 3D spatial hash bucket index for tolerance-based node merging.
/// </summary>
public sealed class GridSpatialIndex : ISpatialIndex
{
    private readonly double _cellSize;
    private readonly List<(double X, double Y, double Z)> _points = new();
    private readonly Dictionary<(long, long, long), List<int>> _buckets = new();

    public GridSpatialIndex(double cellSize = 1.0e-3)
    {
        _cellSize = Math.Max(cellSize, 1.0e-6);
    }

    public void Insert(int id, double x, double y, double z)
    {
        while (_points.Count <= id)
        {
            _points.Add((0, 0, 0));
        }
        _points[id] = (x, y, z);

        var cell = GetCell(x, y, z);
        if (!_buckets.TryGetValue(cell, out var list))
        {
            list = new List<int>();
            _buckets[cell] = list;
        }
        list.Add(id);
    }

    public int? FindNearestWithin(double x, double y, double z, double tolerance)
    {
        double tolSq = tolerance * tolerance;
        var (cx, cy, cz) = GetCell(x, y, z);
        int range = (int)Math.Ceiling(tolerance / _cellSize);

        int? bestId = null;
        double bestDistSq = double.MaxValue;

        for (long dx = -range; dx <= range; dx++)
        {
            for (long dy = -range; dy <= range; dy++)
            {
                for (long dz = -range; dz <= range; dz++)
                {
                    if (!_buckets.TryGetValue((cx + dx, cy + dy, cz + dz), out var ids))
                    {
                        continue;
                    }
                    foreach (int id in ids)
                    {
                        var pt = _points[id];
                        double ddx = pt.X - x;
                        double ddy = pt.Y - y;
                        double ddz = pt.Z - z;
                        double distSq = ddx * ddx + ddy * ddy + ddz * ddz;
                        if (distSq <= tolSq && distSq < bestDistSq)
                        {
                            bestDistSq = distSq;
                            bestId = id;
                        }
                    }
                }
            }
        }

        return bestId;
    }

    private (long, long, long) GetCell(double x, double y, double z)
        => ((long)Math.Floor(x / _cellSize), (long)Math.Floor(y / _cellSize), (long)Math.Floor(z / _cellSize));
}
