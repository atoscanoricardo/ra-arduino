"""
Generador GLB para componentes del presupuesto (RA / WebAR).
Escala: 1 unidad Blender = 1 metro.
Uso:
  blender -b -P generator.py -- --type arduino_uno --output_dir ../output
  blender -b -P generator.py -- --type presupuesto_completo --output_dir ../output
"""
import bpy
import bmesh
import sys
import os
import argparse
import math

# --- utilidades ---
CURRENT_DETAIL = "standard"
CURRENT_SOURCE_OBJ = None
CURRENT_SOURCE_STL = None

def mm(x):
    return x / 1000.0


def clear_scene():
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete()


def new_mat(name, color_rgba):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = color_rgba
        bsdf.inputs["Roughness"].default_value = 0.5
    return mat


def new_mat_pbr(name, color_rgba, roughness=0.45, metallic=0.0):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = color_rgba
        bsdf.inputs["Roughness"].default_value = roughness
        bsdf.inputs["Metallic"].default_value = metallic
    return mat


def assign_mat(obj, mat):
    if obj.data.materials:
        obj.data.materials[0] = mat
    else:
        obj.data.materials.append(mat)


def box(name, sx, sy, sz, loc=(0, 0, 0), mat=None):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    o = bpy.context.object
    o.name = name
    o.scale = (sx / 2, sy / 2, sz / 2)
    if mat:
        assign_mat(o, mat)
    bpy.ops.object.transform_apply(scale=True)
    return o


def cylinder(name, radius, depth, loc=(0, 0, 0), rot=(0, 0, 0), mat=None, verts=24):
    bpy.ops.mesh.primitive_cylinder_add(
        radius=radius, depth=depth, vertices=verts, location=loc, rotation=rot
    )
    o = bpy.context.object
    o.name = name
    if mat:
        assign_mat(o, mat)
    return o


def join_meshes(objects, result_name="Joined"):
    if not objects:
        return None
    if len(objects) == 1:
        objects[0].name = result_name
        return objects[0]
    bpy.ops.object.select_all(action="DESELECT")
    for o in objects:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]
    bpy.ops.object.join()
    joined = bpy.context.object
    joined.name = result_name
    return joined


def translate_mesh_vertices(obj, vec):
    """Mueve la geometría en espacio local; el objeto mantiene origen en (0,0,0)."""
    if obj is None or obj.type != "MESH":
        return
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.translate(bm, verts=bm.verts, vec=vec)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    obj.location = (0.0, 0.0, 0.0)


def apply_ar_scale(obj, ar_scale):
    if not obj or ar_scale == 1.0:
        return obj
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    obj.scale = (ar_scale, ar_scale, ar_scale)
    bpy.ops.object.transform_apply(scale=True)
    return obj


def _select_only(objs):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)


def _try_import_obj(filepath: str):
    # Blender 4+ usa wm.obj_import; en versiones viejas existe import_scene.obj
    if hasattr(bpy.ops.wm, "obj_import"):
        bpy.ops.wm.obj_import(filepath=filepath)
    else:
        bpy.ops.import_scene.obj(filepath=filepath)


def _try_import_stl(filepath: str):
    if hasattr(bpy.ops.wm, "stl_import"):
        bpy.ops.wm.stl_import(filepath=filepath)
    else:
        bpy.ops.import_mesh.stl(filepath=filepath)


def import_reference_model():
    """Importa una malla (OBJ/STL) como base fiel y la deja como un solo mesh.

    Nota: esto retorna SOLO la malla importada (la PCB/base). Los componentes se añaden encima.
    """
    clear_scene()
    imported = []
    before = set(bpy.data.objects)
    if CURRENT_SOURCE_OBJ:
        _try_import_obj(CURRENT_SOURCE_OBJ)
    elif CURRENT_SOURCE_STL:
        _try_import_stl(CURRENT_SOURCE_STL)
    else:
        return None
    after = set(bpy.data.objects)
    imported = [o for o in (after - before) if o.type == "MESH"]
    if not imported:
        # fallback: algunas importaciones no crean nuevos objetos detectables; usa selección
        imported = [o for o in bpy.context.selected_objects if o.type == "MESH"]
    if not imported:
        return None

    _select_only(imported)
    bpy.context.view_layer.objects.active = imported[0]
    if len(imported) > 1:
        bpy.ops.object.join()
    obj = bpy.context.object
    obj.name = "pcb_ref"

    # Normaliza transformaciones
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

    # Limpieza de malla (útil al importar STL/OBJ desde CAD)
    try:
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        # Une vértices casi-coincidentes y recalcula normales
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(obj.data)
        bm.free()
        obj.data.update()
    except Exception:
        pass

    # Centro de PCB al origen (XY centrado; Z tal cual viene)
    bpy.ops.object.origin_set(type="ORIGIN_GEOMETRY", center="BOUNDS")
    obj.location = (0.0, 0.0, 0.0)
    bpy.ops.object.transform_apply(location=True, rotation=False, scale=False)
    return obj


def apply_lod(obj, detail: str):
    """Genera LODs por decimate manteniendo el mismo mesh."""
    if obj is None or obj.type != "MESH":
        return obj
    if detail == "high":
        return obj
    # Standard/Lite: decimate más agresivo
    ratio = 0.55 if detail == "standard" else 0.20
    mod = obj.modifiers.new(name=f"Decimate_{detail}", type="DECIMATE")
    mod.ratio = ratio
    mod.use_collapse_triangulate = True
    bpy.context.view_layer.objects.active = obj
    _select_only([obj])
    bpy.ops.object.modifier_apply(modifier=mod.name)
    return obj


def recolor_uno_mesh_without_textures(obj):
    """Asigna colores por zonas para malla única (STEP->STL) sin texturas."""
    if obj is None or obj.type != "MESH":
        return obj

    # Materiales base
    m_pcb = new_mat_pbr("PCB_ArduinoBlue", (0.03, 0.38, 0.80, 1.0), roughness=0.55, metallic=0.0)
    m_plastic = new_mat_pbr("Plastic_Black", (0.07, 0.07, 0.08, 1.0), roughness=0.65, metallic=0.0)
    m_metal = new_mat_pbr("Metal_Silver", (0.78, 0.79, 0.82, 1.0), roughness=0.24, metallic=0.9)
    m_gold = new_mat_pbr("Pin_Gold", (0.88, 0.72, 0.28, 1.0), roughness=0.22, metallic=0.75)
    m_dark_ic = new_mat_pbr("IC_Dark", (0.10, 0.10, 0.11, 1.0), roughness=0.5, metallic=0.0)

    mats = [m_pcb, m_plastic, m_metal, m_gold, m_dark_ic]

    # Reemplaza slots del objeto para controlar índices de material
    obj.data.materials.clear()
    for m in mats:
        obj.data.materials.append(m)

    # Bounding box local para reglas espaciales
    bb = obj.bound_box
    xs = [v[0] for v in bb]
    ys = [v[1] for v in bb]
    zs = [v[2] for v in bb]
    minx, maxx = min(xs), max(xs)
    miny, maxy = min(ys), max(ys)
    minz, maxz = min(zs), max(zs)
    sx = max(maxx - minx, 1e-9)
    sy = max(maxy - miny, 1e-9)
    sz = max(maxz - minz, 1e-9)

    mesh = obj.data
    verts = mesh.vertices

    for poly in mesh.polygons:
        c = poly.center
        nx = (c.x - minx) / sx
        ny = (c.y - miny) / sy
        nz = (c.z - minz) / sz

        # Valor por defecto: PCB azul
        mat_idx = 0

        # Zonas elevadas: componentes
        if nz > 0.18:
            mat_idx = 4  # IC oscuro por defecto

            # USB metálico (zona izquierda-superior)
            if nx < 0.20 and ny > 0.52:
                mat_idx = 2
            # Jack y plásticos oscuros (izquierda-inferior)
            elif nx < 0.24 and ny < 0.35:
                mat_idx = 1
            # Headers negros alrededor de bordes
            elif (ny > 0.90 or ny < 0.10 or nx < 0.08 or nx > 0.92) and nz > 0.30:
                mat_idx = 1
            # Pines dorados sobre headers (muy altos y cerca bordes)
            elif (ny > 0.88 or ny < 0.12 or nx < 0.10 or nx > 0.90) and nz > 0.52:
                mat_idx = 3
            # Latas/caps y metales altos
            elif nz > 0.55:
                mat_idx = 2

        poly.material_index = mat_idx

    mesh.update()
    return obj


def _z_top_of_obj(obj):
    # Devuelve la Z superior del bounding box en coords locales (obj centrado en origen)
    zs = [v[2] for v in obj.bound_box]
    return max(zs)


def _make_arduino_components(w, d, z_top, detail):
    """Crea componentes simplificados y los posiciona sobre la PCB."""
    m_usb = new_mat_pbr("USB", (0.78, 0.79, 0.82, 1.0), roughness=0.22, metallic=0.85)
    m_black = new_mat_pbr("Black", (0.08, 0.08, 0.09, 1.0), roughness=0.55, metallic=0.0)
    m_header = new_mat_pbr("Header", (0.04, 0.04, 0.05, 1.0), roughness=0.6, metallic=0.0)
    m_cap = new_mat_pbr("Cap", (0.72, 0.75, 0.79, 1.0), roughness=0.3, metallic=0.65)
    m_pin = new_mat_pbr("Pin", (0.88, 0.72, 0.28, 1.0), roughness=0.25, metallic=0.75)
    m_silk = new_mat_pbr("Silk", (0.92, 0.95, 1.0, 1.0), roughness=0.35, metallic=0.0)
    parts = []

    # Convención: board centrada en (0,0). w=X, d=Y.
    z0 = z_top

    # USB-B (izquierda, arriba)
    parts.append(box("usb_shell", mm(12.0), mm(16.0), mm(10.5), loc=(-w / 2 - mm(4.2), mm(8.0), z0 + mm(5.25)), mat=m_usb))
    parts.append(box("usb_core", mm(8.0), mm(10.5), mm(6.4), loc=(-w / 2 - mm(2.7), mm(8.0), z0 + mm(3.2)), mat=m_black))

    # Jack DC (izquierda, abajo)
    parts.append(cylinder("dc_jack", mm(4.8), mm(11.5), loc=(-w / 2 + mm(8.2), -d / 2 + mm(6.8), z0 + mm(4.8)), rot=(math.pi / 2, 0, 0), mat=m_black, verts=24))
    parts.append(cylinder("dc_jack_ring", mm(2.1), mm(1.6), loc=(-w / 2 + mm(2.4), -d / 2 + mm(6.8), z0 + mm(4.8)), rot=(math.pi / 2, 0, 0), mat=m_usb, verts=16))

    # Headers hembra (bordes)
    h_h = mm(8.5)
    parts.append(box("hdr_top_l", mm(34.3), mm(2.6), h_h, loc=(mm(0.8), d / 2 - mm(3.0), z0 + h_h / 2), mat=m_header))
    parts.append(box("hdr_top_r", mm(24.2), mm(2.6), h_h, loc=(mm(24.6), d / 2 - mm(3.0), z0 + h_h / 2), mat=m_header))
    parts.append(box("hdr_bot_l", mm(15.0), mm(2.6), h_h, loc=(mm(-15.5), -d / 2 + mm(3.0), z0 + h_h / 2), mat=m_header))
    parts.append(box("hdr_bot_r", mm(15.3), mm(2.6), h_h, loc=(mm(7.0), -d / 2 + mm(3.0), z0 + h_h / 2), mat=m_header))
    parts.append(box("hdr_power", mm(2.6), mm(18.0), h_h, loc=(-w / 2 + mm(3.0), mm(-13.0), z0 + h_h / 2), mat=m_header))
    parts.append(box("hdr_digital", mm(2.6), mm(35.2), h_h, loc=(w / 2 - mm(3.0), mm(2.0), z0 + h_h / 2), mat=m_header))

    # ICSP 2x3
    parts.append(box("icsp_blk", mm(5.0), mm(7.6), mm(5.8), loc=(w / 2 - mm(8.0), mm(8.4), z0 + mm(2.9)), mat=m_header))
    if detail == "high":
        for cx in range(2):
            for cy in range(3):
                parts.append(cylinder(f"icsp_pin_{cx}_{cy}", mm(0.3), mm(2.0), loc=(w / 2 - mm(9.0) + mm(2.5) * cx, mm(6.4) + mm(2.5) * cy, z0 + mm(5.4)), mat=m_pin, verts=10))

    # Componentes SMD
    parts.append(box("mcu_qfp", mm(7.2), mm(7.2), mm(1.4), loc=(mm(1.5), mm(2.5), z0 + mm(0.7)), mat=m_black))
    parts.append(cylinder("xtal_16mhz", mm(5.0), mm(2.8), loc=(mm(-8.5), mm(4.5), z0 + mm(1.4)), rot=(math.pi / 2, 0, 0), mat=m_usb, verts=20))
    parts.append(box("usb_uart", mm(9.0), mm(6.2), mm(1.6), loc=(mm(-13.5), mm(5.6), z0 + mm(0.8)), mat=m_black))
    parts.append(box("reg", mm(6.2), mm(6.0), mm(1.8), loc=(mm(-19.0), mm(-8.5), z0 + mm(0.9)), mat=m_black))

    # Caps
    parts.append(cylinder("cap_1", mm(3.2), mm(6.4), loc=(mm(-12.0), mm(-18.5), z0 + mm(3.2)), mat=m_cap, verts=20))
    parts.append(cylinder("cap_2", mm(3.2), mm(6.4), loc=(mm(-4.6), mm(-18.5), z0 + mm(3.2)), mat=m_cap, verts=20))

    # Reset + silk volumétrico mínimo
    parts.append(box("reset_btn", mm(3.8), mm(3.8), mm(1.8), loc=(w / 2 - mm(3.8), d / 2 - mm(3.8), z0 + mm(0.9)), mat=m_black))
    if detail != "lite":
        parts.append(box("silk_uno", mm(10), mm(3), mm(0.2), loc=(mm(16), mm(10), z0 + mm(0.1)), mat=m_silk))
        parts.append(box("silk_power", mm(10), mm(1.2), mm(0.2), loc=(mm(-3), mm(-20.5), z0 + mm(0.1)), mat=m_silk))
        parts.append(box("silk_analog", mm(13), mm(1.2), mm(0.2), loc=(mm(13), mm(-20.5), z0 + mm(0.1)), mat=m_silk))

    return parts


def is_high_detail():
    return CURRENT_DETAIL == "high"


def is_lite_detail():
    return CURRENT_DETAIL == "lite"


def add_pin_row(parts, count, pitch_mm, pin_len_mm, pin_r_mm, start_xyz, axis="x", mat=None, name_prefix="pin"):
    sx, sy, sz = start_xyz
    for i in range(count):
        if axis == "x":
            loc = (sx + mm(pitch_mm) * i, sy, sz)
        else:
            loc = (sx, sy + mm(pitch_mm) * i, sz)
        parts.append(cylinder(f"{name_prefix}_{i}", mm(pin_r_mm), mm(pin_len_mm), loc=loc, mat=mat))


# --- componentes (aprox. dimensiones reales) ---

def create_resistor(value_str):
    clear_scene()
    body = mm(6.5)
    rad = mm(1.2)
    m_body = new_mat("ResistorBody", (0.82, 0.72, 0.55, 1.0))
    m_lead = new_mat("Lead", (0.75, 0.75, 0.78, 1.0))
    parts = []
    c = cylinder("R_body", rad, body, loc=(0, 0, 0), rot=(math.pi / 2, 0, 0), mat=m_body)
    parts.append(c)
    leg = mm(15)
    lr = mm(0.25)
    parts.append(
        cylinder("R_leg1", lr, leg, loc=(body / 2 + leg / 2, 0, 0), rot=(0, math.pi / 2, 0), mat=m_lead)
    )
    parts.append(
        cylinder(
            "R_leg2",
            lr,
            leg,
            loc=(-body / 2 - leg / 2, 0, 0),
            rot=(0, math.pi / 2, 0),
            mat=m_lead,
        )
    )
    join_meshes(parts, f"Resistor_{value_str}")
    return bpy.context.object


def create_capacitor(value_str):
    clear_scene()
    # electrolítico pequeño
    h, r = mm(12), mm(3.5)
    m_can = new_mat("CapCan", (0.15, 0.15, 0.18, 1.0))
    m_top = new_mat("CapTop", (0.2, 0.15, 0.1, 1.0))
    parts = []
    parts.append(cylinder("C_body", r, h, loc=(0, 0, 0), mat=m_can))
    parts.append(cylinder("C_top", r * 0.35, mm(1.5), loc=(0, 0, h / 2 + mm(0.5)), mat=m_top))
    leg = mm(10)
    lr = mm(0.2)
    m_lead = new_mat("Lead", (0.75, 0.75, 0.78, 1.0))
    parts.append(cylinder("leg1", lr, leg, loc=(r * 0.4, 0, -h / 2 - leg / 2), mat=m_lead))
    parts.append(cylinder("leg2", lr, leg, loc=(-r * 0.4, 0, -h / 2 - leg / 2), mat=m_lead))
    join_meshes(parts, f"Capacitor_{value_str}")
    return bpy.context.object


def create_arduino_uno():
    # Si hay un modelo de referencia, úsalo (más fiel que el procedural)
    if CURRENT_SOURCE_OBJ or CURRENT_SOURCE_STL:
        pcb = import_reference_model()
        if pcb is None:
            return None

        # Si la fuente es STL (STEP convertido), usualmente ya contiene TODO el modelo.
        # Recoloreamos por zonas sin texturas para diferenciar microcomponentes.
        if CURRENT_SOURCE_STL:
            obj = pcb
            recolor_uno_mesh_without_textures(obj)
            apply_lod(obj, CURRENT_DETAIL)
            return obj

        # Dimensiones desde el modelo real importado
        w, d, _ = pcb.dimensions[0], pcb.dimensions[1], pcb.dimensions[2]
        z_top = _z_top_of_obj(pcb)

        parts = [pcb] + _make_arduino_components(w, d, z_top, CURRENT_DETAIL)
        obj = join_meshes(parts, "Arduino_UNO_R3")

        # LOD sobre el conjunto ensamblado
        apply_lod(obj, CURRENT_DETAIL)
        return obj

    clear_scene()
    # Arduino UNO SMD R3 con layout compacto anclado al PCB
    w, d = mm(68.6), mm(53.4)
    pcb_t = mm(2.4)
    z0 = pcb_t
    m_pcb = new_mat("PCB", (0.05, 0.38, 0.68, 1.0))
    m_usb = new_mat("USB", (0.72, 0.72, 0.75, 1.0))
    m_black = new_mat("Black", (0.10, 0.10, 0.11, 1.0))
    m_header = new_mat("Header", (0.07, 0.07, 0.08, 1.0))
    m_silk = new_mat("Silk", (0.88, 0.9, 0.95, 1.0))
    m_cap = new_mat("Cap", (0.70, 0.72, 0.75, 1.0))
    m_pin = new_mat("Pin", (0.85, 0.76, 0.38, 1.0))
    parts = []

    parts.append(box("pcb", w, d, pcb_t, loc=(0, 0, pcb_t / 2), mat=m_pcb))
    parts.append(box("pcb_skin", w * 0.995, d * 0.995, mm(0.22), loc=(0, 0, z0 + mm(0.11)), mat=m_pcb))

    # USB-B y jack DC en borde izquierdo
    parts.append(box("usb_shell", mm(12.0), mm(16.0), mm(10.5), loc=(-w / 2 - mm(4.2), mm(8.0), z0 + mm(5.25)), mat=m_usb))
    parts.append(box("usb_core", mm(8.0), mm(10.5), mm(6.4), loc=(-w / 2 - mm(2.7), mm(8.0), z0 + mm(3.2)), mat=m_black))
    parts.append(cylinder("dc_jack", mm(4.8), mm(11.5), loc=(-w / 2 + mm(8.2), -d / 2 + mm(6.8), z0 + mm(4.8)), rot=(math.pi / 2, 0, 0), mat=m_black, verts=24))
    parts.append(cylinder("dc_jack_ring", mm(2.1), mm(1.6), loc=(-w / 2 + mm(2.4), -d / 2 + mm(6.8), z0 + mm(4.8)), rot=(math.pi / 2, 0, 0), mat=m_usb, verts=16))

    # Headers hembra sobre bordes
    h_h = mm(8.5)
    parts.append(box("hdr_top_l", mm(34.3), mm(2.6), h_h, loc=(mm(0.8), d / 2 - mm(3.0), z0 + h_h / 2), mat=m_header))
    parts.append(box("hdr_top_r", mm(24.2), mm(2.6), h_h, loc=(mm(24.6), d / 2 - mm(3.0), z0 + h_h / 2), mat=m_header))
    parts.append(box("hdr_bot_l", mm(15.0), mm(2.6), h_h, loc=(mm(-15.5), -d / 2 + mm(3.0), z0 + h_h / 2), mat=m_header))
    parts.append(box("hdr_bot_r", mm(15.3), mm(2.6), h_h, loc=(mm(7.0), -d / 2 + mm(3.0), z0 + h_h / 2), mat=m_header))
    parts.append(box("hdr_power", mm(2.6), mm(18.0), h_h, loc=(-w / 2 + mm(3.0), mm(-13.0), z0 + h_h / 2), mat=m_header))
    parts.append(box("hdr_digital", mm(2.6), mm(35.2), h_h, loc=(w / 2 - mm(3.0), mm(2.0), z0 + h_h / 2), mat=m_header))

    # ICSP 2x3
    parts.append(box("icsp_blk", mm(5.0), mm(7.6), mm(5.8), loc=(w / 2 - mm(8.0), mm(8.4), z0 + mm(2.9)), mat=m_header))
    if is_high_detail():
        for cx in range(2):
            for cy in range(3):
                parts.append(cylinder(f"icsp_pin_{cx}_{cy}", mm(0.3), mm(2.0), loc=(w / 2 - mm(9.0) + mm(2.5) * cx, mm(6.4) + mm(2.5) * cy, z0 + mm(5.4)), mat=m_pin, verts=10))

    # Componentes SMD apoyados sobre superficie
    parts.append(box("mcu_qfp", mm(7.2), mm(7.2), mm(1.4), loc=(mm(1.5), mm(2.5), z0 + mm(0.7)), mat=m_black))
    parts.append(cylinder("xtal_16mhz", mm(5.0), mm(2.8), loc=(mm(-8.5), mm(4.5), z0 + mm(1.4)), rot=(math.pi / 2, 0, 0), mat=m_usb, verts=20))
    parts.append(cylinder("xtal_aux", mm(4.2), mm(2.5), loc=(mm(-8.0), mm(-14.0), z0 + mm(1.3)), rot=(math.pi / 2, 0, 0), mat=m_usb, verts=20))
    parts.append(box("usb_uart", mm(9.0), mm(6.2), mm(1.6), loc=(mm(-13.5), mm(5.6), z0 + mm(0.8)), mat=m_black))
    parts.append(box("reg", mm(6.2), mm(6.0), mm(1.8), loc=(mm(-19.0), mm(-8.5), z0 + mm(0.9)), mat=m_black))
    parts.append(cylinder("cap_1", mm(3.2), mm(6.4), loc=(mm(-12.0), mm(-18.5), z0 + mm(3.2)), mat=m_cap, verts=20))
    parts.append(cylinder("cap_2", mm(3.2), mm(6.4), loc=(mm(-4.6), mm(-18.5), z0 + mm(3.2)), mat=m_cap, verts=20))

    # Boton reset y led
    parts.append(box("reset_btn", mm(3.8), mm(3.8), mm(1.8), loc=(w / 2 - mm(3.8), d / 2 - mm(3.8), z0 + mm(0.9)), mat=m_black))
    if not is_lite_detail():
        parts.append(cylinder("pwr_led", mm(0.8), mm(1.0), loc=(mm(-22.0), mm(18.0), z0 + mm(0.5)), mat=new_mat("LedGreen", (0.1, 0.8, 0.2, 1.0)), verts=12))

    # Marcados volumetricos minimos
    if not is_lite_detail():
        parts.append(box("silk_uno", mm(10), mm(3), mm(0.2), loc=(mm(16), mm(10), z0 + mm(0.1)), mat=m_silk))
        parts.append(box("silk_power", mm(10), mm(1.2), mm(0.2), loc=(mm(-3), mm(-20.5), z0 + mm(0.1)), mat=m_silk))
        parts.append(box("silk_analog", mm(13), mm(1.2), mm(0.2), loc=(mm(13), mm(-20.5), z0 + mm(0.1)), mat=m_silk))

    # Agujeros de montaje como cilindros superficiales (no planos)
    for i, (hx, hy) in enumerate([
        (-w / 2 + mm(3.5), d / 2 - mm(3.5)),
        (w / 2 - mm(3.5), d / 2 - mm(3.5)),
        (-w / 2 + mm(15.0), -d / 2 + mm(3.5)),
        (w / 2 - mm(3.5), -d / 2 + mm(3.5)),
    ]):
        parts.append(cylinder(f"mount_{i}", mm(1.5), mm(0.8), loc=(hx, hy, z0 + mm(0.4)), mat=m_silk, verts=16))

    join_meshes(parts, "Arduino_UNO_R3")
    obj = bpy.context.object
    # Origen GLB en el centro de la placa: PCB va de z=0 a z=pcb_t → centro en z=pcb_t/2
    translate_mesh_vertices(obj, (0.0, 0.0, -pcb_t / 2))
    return obj


def create_dht11():
    clear_scene()
    m_pcb = new_mat("PCB", (0.15, 0.35, 0.65, 1.0))
    m_cap = new_mat("Cap", (0.2, 0.4, 0.75, 1.0))
    m_pin = new_mat("Pin", (0.8, 0.78, 0.72, 1.0))
    parts = []
    parts.append(box("pcb", mm(27), mm(59), mm(4), loc=(0, 0, mm(2)), mat=m_pcb))
    parts.append(
        cylinder(
            "sensor",
            mm(6),
            mm(9),
            loc=(0, mm(12), mm(8)),
            mat=m_cap,
        )
    )
    # Rejilla frontal del DHT11 (ranuras)
    for i in range(5):
        parts.append(box(f"slot_v_{i}", mm(1.0), mm(14), mm(0.8), loc=(mm(-4) + mm(2) * i, mm(18), mm(8)), mat=m_cap))
    # Pines
    add_pin_row(parts, count=4, pitch_mm=2.54, pin_len_mm=6, pin_r_mm=0.35, start_xyz=(mm(-3.8), mm(-26), mm(1)), axis="x", mat=m_pin, name_prefix="dht_pin")
    join_meshes(parts, "DHT11")
    return bpy.context.object


def create_mpu6050():
    clear_scene()
    m_pcb = new_mat("PCB", (0.1, 0.5, 0.15, 1.0))
    m_ic = new_mat("IC", (0.1, 0.1, 0.1, 1.0))
    m_pin = new_mat("Pin", (0.85, 0.8, 0.5, 1.0))
    parts = []
    parts.append(box("pcb", mm(21), mm(16), mm(3), loc=(0, 0, mm(1.5)), mat=m_pcb))
    parts.append(box("chip", mm(8), mm(8), mm(2), loc=(0, 0, mm(4)), mat=m_ic))
    add_pin_row(parts, count=8, pitch_mm=2.54, pin_len_mm=5, pin_r_mm=0.3, start_xyz=(mm(-8.9), mm(-9), mm(1.5)), axis="y", mat=m_pin, name_prefix="mpu_pin")
    join_meshes(parts, "MPU6050")
    return bpy.context.object


def create_nrf24l01():
    clear_scene()
    m_pcb = new_mat("PCB", (0.2, 0.2, 0.22, 1.0))
    m_ic = new_mat("IC", (0.05, 0.05, 0.05, 1.0))
    m_ant = new_mat("Antenna", (0.15, 0.15, 0.15, 1.0))
    m_pin = new_mat("Pin", (0.85, 0.8, 0.5, 1.0))
    parts = []
    pw, pd = mm(29), mm(15)
    parts.append(box("pcb", pw, pd, mm(3), loc=(0, 0, mm(1.5)), mat=m_pcb))
    parts.append(box("nrf_ic", mm(10), mm(8), mm(2), loc=(mm(2), 0, mm(4)), mat=m_ic))
    # Antena PCB ~25mm
    parts.append(
        box("antenna", mm(25), mm(8), mm(1), loc=(-pw / 2 - mm(12.5), 0, mm(2)), mat=m_ant)
    )
    if is_lite_detail():
        add_pin_row(parts, count=4, pitch_mm=4.0, pin_len_mm=4, pin_r_mm=0.4, start_xyz=(pw / 2 - mm(2), mm(-6), mm(1.5)), axis="y", mat=m_pin, name_prefix="nrf_pin_lite")
    else:
        add_pin_row(parts, count=8, pitch_mm=2.0, pin_len_mm=5 if not is_high_detail() else 6, pin_r_mm=0.28, start_xyz=(pw / 2 - mm(2), mm(-7), mm(1.5)), axis="y", mat=m_pin, name_prefix="nrf_pin")
        if is_high_detail():
            parts.append(box("ant_trace", mm(22), mm(1.2), mm(0.6), loc=(-pw / 2 - mm(12), 0, mm(2.2)), mat=new_mat("Copper", (0.7, 0.45, 0.2, 1.0))))
    join_meshes(parts, "NRF24L01")
    return bpy.context.object


def create_battery_18650():
    clear_scene()
    r, h = mm(9), mm(65)
    m_body = new_mat("Cell", (0.25, 0.25, 0.28, 1.0))
    m_pos = new_mat("Pos", (0.9, 0.85, 0.2, 1.0))
    parts = []
    parts.append(cylinder("cell", r, h, loc=(0, 0, 0), rot=(math.pi / 2, 0, 0), mat=m_body))
    parts.append(
        cylinder(
            "tip",
            r * 0.35,
            mm(2),
            loc=(h / 2 + mm(1), 0, 0),
            rot=(0, math.pi / 2, 0),
            mat=m_pos,
        )
    )
    join_meshes(parts, "Battery_18650")
    return bpy.context.object


def create_holder_18650():
    clear_scene()
    m_plastic = new_mat("Holder", (0.05, 0.05, 0.05, 1.0))
    # Porta 1 celda: canal + pestañas
    w, h, dep = mm(22), mm(21), mm(70)
    parts = []
    parts.append(box("base", w, dep, mm(2), loc=(0, 0, mm(1)), mat=m_plastic))
    parts.append(box("wall_l", mm(2), dep, h, loc=(-w / 2 + mm(1), 0, h / 2 + mm(1)), mat=m_plastic))
    parts.append(box("wall_r", mm(2), dep, h, loc=(w / 2 - mm(1), 0, h / 2 + mm(1)), mat=m_plastic))
    join_meshes(parts, "Holder_18650")
    return bpy.context.object


def create_switch_mini():
    clear_scene()
    m_body = new_mat("SwBody", (0.05, 0.05, 0.06, 1.0))
    m_lever = new_mat("Lever", (0.9, 0.9, 0.9, 1.0))
    parts = []
    parts.append(box("body", mm(6.5), mm(3.5), mm(3.8), loc=(0, 0, mm(1.9)), mat=m_body))
    parts.append(box("toggle", mm(2), mm(1.5), mm(2), loc=(0, mm(2), mm(5)), mat=m_lever))
    join_meshes(parts, "Switch_Mini")
    return bpy.context.object


def create_breadboard_400():
    clear_scene()
    m_white = new_mat("BB", (0.92, 0.92, 0.9, 1.0))
    m_slot = new_mat("Slot", (0.7, 0.65, 0.2, 1.0))
    m_hole = new_mat("Hole", (0.82, 0.82, 0.82, 1.0))
    parts = []
    w, d, t = mm(84), mm(55), mm(8.5)
    parts.append(box("base", w, d, t, loc=(0, 0, t / 2), mat=m_white))
    parts.append(box("groove", w * 0.92, mm(3), mm(1.5), loc=(0, 0, t + mm(0.5)), mat=m_slot))
    # Patrón visible de perforaciones simplificado
    if is_lite_detail():
        cols, rows, hole_r = 8, 4, 0.65
    elif is_high_detail():
        cols, rows, hole_r = 21, 10, 0.38
    else:
        cols, rows, hole_r = 15, 8, 0.45
    pitch = mm(4.6)
    x0 = -pitch * (cols - 1) / 2
    y0 = -pitch * (rows - 1) / 2
    for cx in range(cols):
        for ry in range(rows):
            parts.append(
                cylinder(
                    f"h_{cx}_{ry}",
                    mm(hole_r),
                    mm(1.2),
                    loc=(x0 + cx * pitch, y0 + ry * pitch, t + mm(0.6)),
                    mat=m_hole,
                    verts=16 if is_high_detail() else 10,
                )
            )
    if is_high_detail():
        # rieles de alimentación visuales
        parts.append(box("power_rail_p", w * 0.9, mm(1.2), mm(0.5), loc=(0, d / 2 - mm(5), t + mm(0.8)), mat=new_mat("RailRed", (0.75, 0.2, 0.2, 1.0))))
        parts.append(box("power_rail_n", w * 0.9, mm(1.2), mm(0.5), loc=(0, -d / 2 + mm(5), t + mm(0.8)), mat=new_mat("RailBlue", (0.2, 0.25, 0.75, 1.0))))
    join_meshes(parts, "Breadboard_400")
    return bpy.context.object


def create_jumper_female():
    clear_scene()
    m_plastic = new_mat("DupontF", (0.9, 0.2, 0.15, 1.0))
    m_metal = new_mat("Pin", (0.85, 0.8, 0.5, 1.0))
    parts = []
    h = mm(20)
    parts.append(box("housing", mm(2.5), mm(2.5), mm(4), loc=(0, 0, mm(2)), mat=m_plastic))
    parts.append(cylinder("pin", mm(0.35), h, loc=(0, 0, -h / 2 - mm(2)), mat=m_metal))
    join_meshes(parts, "Jumper_Female")
    return bpy.context.object


def create_jumper_male():
    clear_scene()
    m_plastic = new_mat("DupontM", (0.15, 0.15, 0.7, 1.0))
    m_metal = new_mat("Pin", (0.85, 0.8, 0.5, 1.0))
    parts = []
    parts.append(box("housing", mm(2.5), mm(2.5), mm(3), loc=(0, 0, mm(1.5)), mat=m_plastic))
    parts.append(cylinder("pin", mm(0.35), mm(6), loc=(0, 0, -mm(4)), rot=(0, 0, 0), mat=m_metal))
    join_meshes(parts, "Jumper_Male")
    return bpy.context.object


def create_buzzer():
    clear_scene()
    m_black = new_mat("Buzzer", (0.1, 0.1, 0.1, 1.0))
    parts = []
    r, h = mm(6), mm(8)
    parts.append(cylinder("body", r, h, loc=(0, 0, h / 2), mat=m_black))
    parts.append(cylinder("hole", mm(2), mm(2), loc=(0, 0, h + mm(0.5)), mat=m_black))
    join_meshes(parts, "Buzzer")
    return bpy.context.object


def create_led_5mm_red():
    clear_scene()
    m_lens = new_mat("Lens", (0.9, 0.1, 0.1, 1.0))
    m_lead = new_mat("Lead", (0.8, 0.78, 0.72, 1.0))
    parts = []
    # domo
    bpy.ops.mesh.primitive_uv_sphere_add(radius=mm(2.5), segments=28, ring_count=20, location=(0, 0, mm(4)))
    half = bpy.context.object
    half.name = "dome"
    assign_mat(half, m_lens)
    parts.append(half)
    leg_l = mm(22)
    lr = mm(0.2)
    parts.append(
        cylinder("leg1", lr, leg_l, loc=(mm(1.2), 0, -leg_l / 2 + mm(0.5)), mat=m_lead)
    )
    parts.append(
        cylinder("leg2", lr, leg_l, loc=(-mm(1.2), 0, -leg_l / 2 + mm(0.5)), mat=m_lead)
    )
    join_meshes(parts, "LED_5mm_Red")
    return bpy.context.object


def create_multimeter():
    clear_scene()
    m_case = new_mat("Case", (0.15, 0.35, 0.15, 1.0))
    m_screen = new_mat("LCD", (0.2, 0.25, 0.15, 1.0))
    m_probe = new_mat("Probe", (0.9, 0.15, 0.1, 1.0))
    parts = []
    parts.append(box("body", mm(75), mm(150), mm(35), loc=(0, 0, mm(17)), mat=m_case))
    parts.append(box("lcd", mm(50), mm(55), mm(2), loc=(0, mm(25), mm(34)), mat=m_screen))
    # sonda simplificada al lado
    parts.append(cylinder("probe", mm(4), mm(120), loc=(mm(60), 0, mm(10)), rot=(math.pi / 2, 0, 0.2), mat=m_probe))
    join_meshes(parts, "Multimeter_ECO")
    return bpy.context.object


def create_soldering_iron():
    clear_scene()
    m_handle = new_mat("Handle", (0.95, 0.75, 0.15, 1.0))
    m_metal = new_mat("TipMetal", (0.55, 0.55, 0.58, 1.0))
    parts = []
    parts.append(cylinder("handle", mm(10), mm(90), loc=(0, 0, mm(45)), mat=m_handle))
    parts.append(
        cylinder(
            "shaft",
            mm(4),
            mm(60),
            loc=(0, 0, mm(90) + mm(30)),
            mat=m_metal,
        )
    )
    parts.append(
        cylinder(
            "tip",
            mm(1.5),
            mm(8),
            loc=(0, 0, mm(90) + mm(60) + mm(4)),
            mat=m_metal,
        )
    )
    join_meshes(parts, "Soldering_Iron_40W")
    return bpy.context.object


def create_solder_wire():
    clear_scene()
    m_spool = new_mat("Spool", (0.1, 0.1, 0.45, 1.0))
    m_wire = new_mat("Solder", (0.75, 0.75, 0.8, 1.0))
    parts = []
    parts.append(cylinder("spool_o", mm(25), mm(12), loc=(0, 0, 0), mat=m_spool))
    parts.append(cylinder("wire", mm(20), mm(11), loc=(0, 0, 0), mat=m_wire))
    join_meshes(parts, "Solder_Wire")
    return bpy.context.object


def create_solder_paste():
    clear_scene()
    m_tin = new_mat("Tin", (0.35, 0.35, 0.38, 1.0))
    parts = []
    parts.append(cylinder("can", mm(18), mm(8), loc=(0, 0, mm(4)), mat=m_tin))
    parts.append(cylinder("lid", mm(19), mm(2), loc=(0, 0, mm(9)), mat=m_tin))
    join_meshes(parts, "Solder_Paste_8g")
    return bpy.context.object


def create_bmp280():
    clear_scene()
    m_pcb = new_mat("PCB", (0.1, 0.45, 0.15, 1.0))
    m_ic = new_mat("IC", (0.05, 0.05, 0.05, 1.0))
    parts = []
    parts.append(box("pcb", mm(15), mm(12), mm(3), loc=(0, 0, mm(1.5)), mat=m_pcb))
    parts.append(box("chip", mm(4), mm(4), mm(1.5), loc=(0, 0, mm(3.5)), mat=m_ic))
    join_meshes(parts, "BMP280")
    return bpy.context.object


def create_sd_module():
    clear_scene()
    m_pcb = new_mat("PCB", (0.15, 0.15, 0.18, 1.0))
    m_slot = new_mat("Slot", (0.1, 0.1, 0.1, 1.0))
    parts = []
    parts.append(box("pcb", mm(42), mm(24), mm(3), loc=(0, 0, mm(1.5)), mat=m_pcb))
    parts.append(box("socket", mm(18), mm(20), mm(4), loc=(mm(5), 0, mm(5)), mat=m_slot))
    join_meshes(parts, "SD_Card_Module")
    return bpy.context.object


def create_dice():
    clear_scene()
    size = mm(20)  # dado de 20 mm
    r = mm(1.4)    # radio de puntos
    inset = size * 0.32
    z_face = size / 2 + mm(0.25)

    m_body = new_mat_pbr("DiceBody", (0.96, 0.96, 0.96, 1.0), roughness=0.35, metallic=0.0)
    m_pip = new_mat_pbr("DicePip", (0.08, 0.08, 0.08, 1.0), roughness=0.45, metallic=0.0)
    parts = []

    # Cuerpo con bevel para aspecto realista
    bpy.ops.mesh.primitive_cube_add(size=size, location=(0, 0, size / 2))
    body = bpy.context.object
    body.name = "DiceBody"
    assign_mat(body, m_body)
    bev = body.modifiers.new(name="Bevel", type="BEVEL")
    bev.width = mm(1.0)
    bev.segments = 3
    bev.profile = 0.6
    bpy.ops.object.modifier_apply(modifier=bev.name)
    parts.append(body)

    # Posiciones clásicas de caras de dado
    one = [(0, 0)]
    two = [(-inset, -inset), (inset, inset)]
    three = [(-inset, -inset), (0, 0), (inset, inset)]
    four = [(-inset, -inset), (-inset, inset), (inset, -inset), (inset, inset)]
    five = four + [(0, 0)]
    six = [(-inset, -inset), (-inset, 0), (-inset, inset), (inset, -inset), (inset, 0), (inset, inset)]

    faces = [
        ("top", one),
        ("front", two),
        ("right", three),
        ("left", four),
        ("back", five),
        ("bottom", six),
    ]

    for face, coords in faces:
        for i, (a, b) in enumerate(coords):
            if face == "top":
                loc = (a, b, z_face)
                rot = (0, 0, 0)
            elif face == "bottom":
                loc = (a, b, size - z_face)
                rot = (0, 0, 0)
            elif face == "front":
                loc = (a, -size / 2 - mm(0.25), size / 2 + b)
                rot = (math.pi / 2, 0, 0)
            elif face == "back":
                loc = (a, size / 2 + mm(0.25), size / 2 + b)
                rot = (math.pi / 2, 0, 0)
            elif face == "right":
                loc = (size / 2 + mm(0.25), a, size / 2 + b)
                rot = (0, math.pi / 2, 0)
            else:  # left
                loc = (-size / 2 - mm(0.25), a, size / 2 + b)
                rot = (0, math.pi / 2, 0)

            parts.append(cylinder(f"pip_{face}_{i}", r, mm(0.6), loc=loc, rot=rot, mat=m_pip, verts=18))

    join_meshes(parts, "Dice_D6")
    return bpy.context.object


def create_water_molecule():
    clear_scene()
    # Modelo H2O: ángulo ~104.5°
    m_oxygen = new_mat_pbr("Oxygen", (0.86, 0.12, 0.12, 1.0), roughness=0.35, metallic=0.0)
    m_hydrogen = new_mat_pbr("Hydrogen", (0.96, 0.96, 0.98, 1.0), roughness=0.3, metallic=0.0)
    m_bond = new_mat_pbr("Bond", (0.65, 0.65, 0.68, 1.0), roughness=0.35, metallic=0.35)
    parts = []

    # Radios (m)
    r_o = mm(10)
    r_h = mm(6.5)
    bond_len = mm(23)
    half_angle = math.radians(104.5 / 2.0)

    # Oxígeno al centro
    bpy.ops.mesh.primitive_uv_sphere_add(radius=r_o, segments=28, ring_count=20, location=(0, 0, 0))
    o = bpy.context.object
    o.name = "Oxygen"
    assign_mat(o, m_oxygen)
    parts.append(o)

    # Posiciones de hidrógenos (plano XZ)
    h1 = (bond_len * math.sin(half_angle), 0, bond_len * math.cos(half_angle))
    h2 = (-bond_len * math.sin(half_angle), 0, bond_len * math.cos(half_angle))

    for idx, loc in enumerate([h1, h2], start=1):
        bpy.ops.mesh.primitive_uv_sphere_add(radius=r_h, segments=24, ring_count=16, location=loc)
        h = bpy.context.object
        h.name = f"Hydrogen_{idx}"
        assign_mat(h, m_hydrogen)
        parts.append(h)

    # Enlaces O-H
    for idx, loc in enumerate([h1, h2], start=1):
        mid = ((loc[0]) / 2, 0, (loc[2]) / 2)
        dx, dz = loc[0], loc[2]
        length = math.sqrt(dx * dx + dz * dz)
        tilt = math.atan2(dx, dz)  # inclinación respecto a Z
        parts.append(
            cylinder(
                f"Bond_{idx}",
                mm(2.2),
                length,
                loc=mid,
                rot=(0, tilt, 0),
                mat=m_bond,
                verts=18,
            )
        )

    join_meshes(parts, "Water_Molecule_H2O")
    return bpy.context.object


TYPE_CREATORS = {
    "resistor": lambda v: create_resistor(v or "10k"),
    "capacitor": lambda v: create_capacitor(v or "100uf"),
    "arduino_uno": lambda _: create_arduino_uno(),
    "arduino_uno_r3": lambda _: create_arduino_uno(),
    "dht11": lambda _: create_dht11(),
    "mpu6050": lambda _: create_mpu6050(),
    "nrf24l01": lambda _: create_nrf24l01(),
    "battery_18650": lambda _: create_battery_18650(),
    "holder_18650": lambda _: create_holder_18650(),
    "switch_mini": lambda _: create_switch_mini(),
    "breadboard_400": lambda _: create_breadboard_400(),
    "jumper_female": lambda _: create_jumper_female(),
    "jumper_male": lambda _: create_jumper_male(),
    "buzzer": lambda _: create_buzzer(),
    "led_5mm_red": lambda _: create_led_5mm_red(),
    "multimeter": lambda _: create_multimeter(),
    "soldering_iron": lambda _: create_soldering_iron(),
    "solder_wire": lambda _: create_solder_wire(),
    "solder_paste": lambda _: create_solder_paste(),
    "bmp280": lambda _: create_bmp280(),
    "sd_module": lambda _: create_sd_module(),
    "dice": lambda _: create_dice(),
    "water_molecule": lambda _: create_water_molecule(),
}

PRESUPUESTO_EXPORT = [
    ("arduino_uno", "arduino_uno_r3"),
    ("dht11", "dht11"),
    ("mpu6050", "mpu6050"),
    ("nrf24l01", "nrf24l01"),
    ("battery_18650", "battery_18650"),
    ("holder_18650", "holder_18650"),
    ("switch_mini", "switch_mini"),
    ("breadboard_400", "breadboard_400"),
    ("jumper_female", "jumper_female"),
    ("jumper_male", "jumper_male"),
    ("buzzer", "buzzer"),
    ("led_5mm_red", "led_5mm_red"),
    ("multimeter", "multimeter_eco"),
    ("soldering_iron", "soldering_iron_40w"),
    ("solder_wire", "solder_wire"),
    ("solder_paste", "solder_paste_8g"),
    ("bmp280", "bmp280"),
    ("sd_module", "sd_card_module"),
]


def export_glb(path):
    bpy.ops.export_scene.gltf(
        filepath=path,
        export_format="GLB",
        export_yup=True,
        export_apply=True,
    )
    print(f"Exportado: {path}")


def main():
    global CURRENT_DETAIL
    global CURRENT_SOURCE_OBJ
    global CURRENT_SOURCE_STL
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []

    parser = argparse.ArgumentParser()
    parser.add_argument("--type", type=str, default="resistor")
    parser.add_argument("--value", type=str, default="10k")
    parser.add_argument("--output_dir", type=str, default="../output")
    parser.add_argument("--ar_scale", type=float, default=1.0, help="Escala global para visual AR")
    parser.add_argument("--detail", type=str, default="standard", choices=["lite", "standard", "high"], help="Nivel de detalle de malla")
    parser.add_argument("--source_obj", type=str, default="", help="Ruta a OBJ de referencia (UNO real)")
    parser.add_argument("--source_stl", type=str, default="", help="Ruta a STL de referencia (fallback)")
    args, _ = parser.parse_known_args(argv)
    CURRENT_DETAIL = args.detail
    CURRENT_SOURCE_OBJ = args.source_obj.strip() or None
    CURRENT_SOURCE_STL = args.source_stl.strip() or None

    script_dir = os.path.dirname(os.path.abspath(__file__))
    output_folder = os.path.normpath(os.path.join(script_dir, args.output_dir))
    os.makedirs(output_folder, exist_ok=True)

    if args.type == "presupuesto_completo":
        for type_key, file_stem in PRESUPUESTO_EXPORT:
            creator = TYPE_CREATORS.get(type_key)
            if not creator:
                continue
            obj = creator(args.value if type_key in ("resistor", "capacitor") else None)
            apply_ar_scale(obj, args.ar_scale)
            suffix = "" if args.detail == "standard" else f"_{args.detail}"
            out = os.path.join(output_folder, f"{file_stem}{suffix}.glb")
            export_glb(out)
        print("Lote presupuesto_completo finalizado.")
        return

    creator = TYPE_CREATORS.get(args.type)
    if creator:
        obj = creator(args.value)
        apply_ar_scale(obj, args.ar_scale)
        safe_value = args.value.replace("/", "_").replace(" ", "_")
        name = f"{args.type}_{safe_value}" if args.type in ("resistor", "capacitor") else args.type
        suffix = "" if args.detail == "standard" else f"_{args.detail}"
        out = os.path.join(output_folder, f"{name}{suffix}.glb")
        export_glb(out)
    else:
        print(f"Tipo desconocido: {args.type}. Usa uno de: {', '.join(sorted(TYPE_CREATORS))}")
        sys.exit(1)


if __name__ == "__main__":
    main()
