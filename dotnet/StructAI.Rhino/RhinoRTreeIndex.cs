using Rhino.Geometry;
using StructAI.Core;

namespace StructAI.Rhino;

/// <summary>
/// Spatial index backed by <see cref="RTree"/> for tolerance-based node merging.
/// </summary>
public sealed class RhinoRTreeIndex : ISpatialIndex, IDisposable
{
    private readonly RTree _tree = new();
    private readonly List<Point3d> _points = new();
    private readonly List<bool> _occupied = new();
    private bool _disposed;

    public void Insert(int id, double x, double y, double z)
    {
        ObjectDisposedException.ThrowIf(_disposed, this);
        if (id < 0)
        {
            throw new ArgumentOutOfRangeException(nameof(id), "Spatial index id must be non-negative.");
        }

        var point = new Point3d(x, y, z);
        while (_points.Count <= id)
        {
            _points.Add(Point3d.Unset);
            _occupied.Add(false);
        }

        if (_occupied[id])
        {
            _tree.Remove(_points[id], id);
        }

        _points[id] = point;
        _occupied[id] = true;
        _tree.Insert(point, id);
    }

    public int? FindNearestWithin(double x, double y, double z, double tolerance)
    {
        ObjectDisposedException.ThrowIf(_disposed, this);
        if (tolerance < 0.0 || _points.Count == 0)
        {
            return null;
        }

        var query = new Point3d(x, y, z);
        double tolSq = tolerance * tolerance;
        // Expand search sphere slightly above zero so exact boundary matches are never culled by RTree precision.
        double searchRadius = tolerance > 0.0 ? tolerance * (1.0 + 1.0e-9) : 1.0e-12;

        int? bestId = null;
        double bestDistSq = double.MaxValue;

        _tree.Search(new Sphere(query, searchRadius), (_, e) =>
        {
            int candidateId = e.Id;
            if (candidateId < 0 || candidateId >= _points.Count || !_occupied[candidateId])
            {
                return;
            }

            Point3d candidate = _points[candidateId];
            double dx = candidate.X - x;
            double dy = candidate.Y - y;
            double dz = candidate.Z - z;
            double distSq = dx * dx + dy * dy + dz * dz;
            if (distSq <= tolSq && distSq < bestDistSq)
            {
                bestDistSq = distSq;
                bestId = candidateId;
            }
        });

        return bestId;
    }

    public void Dispose()
    {
        if (_disposed)
        {
            return;
        }

        _tree.Dispose();
        _disposed = true;
    }
}
