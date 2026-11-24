using Rhino;

namespace StructAI.Rhino;

/// <summary>
/// Unit conversion helpers between Rhino document units and USM meters.
/// </summary>
public static class RhinoUnitHelper
{
    public static double GetScaleToMeters(UnitSystem unitSystem)
    {
        return unitSystem switch
        {
            UnitSystem.Meters => 1.0,
            UnitSystem.Millimeters => 0.001,
            UnitSystem.Centimeters => 0.01,
            UnitSystem.Decimeters => 0.1,
            UnitSystem.Feet => 0.3048,
            UnitSystem.Inches => 0.0254,
            UnitSystem.None or UnitSystem.Unset => 1.0,
            _ => FallbackUnitScale(unitSystem),
        };
    }

    private static double FallbackUnitScale(UnitSystem unitSystem)
    {
        double scale = RhinoMath.UnitScale(unitSystem, UnitSystem.Meters);
        return double.IsFinite(scale) && scale > 0.0 ? scale : 1.0;
    }
}
