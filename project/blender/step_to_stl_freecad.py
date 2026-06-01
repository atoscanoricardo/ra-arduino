import sys
import os

step_path = sys.argv[1]
out_stl = sys.argv[2]

def die(msg):
    print(msg)
    sys.exit(2)

if not os.path.exists(step_path):
    die(f"STEP not found: {step_path}")

try:
    import FreeCAD
    import Part
    import Mesh
    import MeshPart
except Exception as e:
    die(f"FreeCAD import failed: {e}")

# Create a new doc
try:
    doc = FreeCAD.newDocument("STEP")
except Exception:
    doc = FreeCAD.ActiveDocument

shape = Part.read(step_path)

# Tessellate: tune deflection for balance between detail and polycount
# Smaller deflection => more triangles.
lin_def = 0.08  # mm-ish in typical STEP units; works well for electronics
ang_def = 0.35  # radians

mesh = MeshPart.meshFromShape(Shape=shape, LinearDeflection=lin_def, AngularDeflection=ang_def, Relative=False)

# Ensure output directory exists
os.makedirs(os.path.dirname(out_stl), exist_ok=True)
mesh.write(out_stl)
print(f"Wrote STL: {out_stl}")
