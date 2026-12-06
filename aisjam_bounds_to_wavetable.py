bl_info = {
    "name": "Aisjam — Bounds to Wavetable",
    "author": "Aisjam",
    "version": (1, 1, 0),
    "blender": (4, 2, 0),
    "location": "3D View > Sidebar > Wavetable",
    "description": "Convert orthographic mesh projections into audio wavetable frames",
    "category": "Import-Export",
}

import os
import struct
import numpy as np
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty
from bpy_extras.io_utils import ExportHelper
from mathutils import Vector
from mathutils.bvhtree import BVHTree

# Coordinates (screen right, screen up, toward viewer).
AXES = {
    "PX": ((0, 1, 0), (0, 0, 1), (1, 0, 0)),
    "NX": ((0, -1, 0), (0, 0, 1), (-1, 0, 0)),
    "PY": ((-1, 0, 0), (0, 0, 1), (0, 1, 0)),
    "NY": ((1, 0, 0), (0, 0, 1), (0, -1, 0)),
    "PZ": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "NZ": ((-1, 0, 0), (0, 1, 0), (0, 0, -1)),
}
DIRECTIONS = [(key, label, "View from " + label + " toward the mesh") for key, label in
              (("PX", "+X"), ("PY", "+Y"), ("PZ", "+Z"),
               ("NX", "-X"), ("NY", "-Y"), ("NZ", "-Z"))]
SIZES = [(str(n), str(n), "Samples in each single-cycle frame")
         for n in (64, 128, 256, 512, 1024, 2048, 4096)]
MAX_SAMPLES = 4_194_304


class BTW_Settings(bpy.types.PropertyGroup):
    source: EnumProperty(name="Mesh Source", items=[
        ("SELECTED", "Selected Meshes", "Project all selected meshes together, keeping their relative positions"),
        ("ACTIVE", "Active Mesh", "Project only the active mesh")], default="SELECTED")
    direction: EnumProperty(name="Direction", items=DIRECTIONS, default="PZ")
    space: EnumProperty(name="Space", items=[
        ("WORLD", "World", "Use world axes and preserve relative world transforms"),
        ("LOCAL", "Local", "Use the active (or first selected) mesh as the reference coordinate system")], default="LOCAL")
    projection: EnumProperty(name="Projection", items=[
        ("BOUNDS", "Projected Bounds", "Fill the outer silhouette extent of each scanline"),
        ("MASK", "Silhouette", "Preserve holes and gaps in the projected footprint"),
        ("DEPTH", "Surface Depth", "Map the nearest visible surface to amplitude"),
        ("THICKNESS", "Depth Span", "Map distance between frontmost and backmost surfaces to amplitude")
    ], default="BOUNDS")
    frame_size: EnumProperty(name="Window Size", items=SIZES, default="2048")
    frame_count: IntProperty(name="Frames", min=1, max=256, default=64)
    padding: FloatProperty(name="Side Padding", description="Positive adds space; negative zooms horizontally into the shared projection centre",
                          subtype="PERCENTAGE", min=-200, max=40, soft_min=-50, soft_max=40, default=5)
    reverse_frames: BoolProperty(name="Reverse Frame Order", default=False)
    reverse_samples: BoolProperty(name="Reverse Samples", default=False)
    remove_dc: BoolProperty(name="Remove DC Offset", default=True)
    normalise: EnumProperty(name="Normalise", items=[
        ("GLOBAL", "Whole Table", "Preserve relative levels between frames"),
        ("FRAME", "Per Frame", "Peak-normalise every non-silent frame"),
        ("NONE", "None", "Do not peak-normalise")], default="GLOBAL")
    window: EnumProperty(name="Window Function", items=[
        ("NONE", "None", "Keep the projected waveform shape"),
        ("HANN", "Hann", "Taper the full cycle toward both edges"),
        ("EDGE", "Edge Fade", "Taper only the outer 5 percent of the cycle")
    ], default="NONE")
    sample_rate: EnumProperty(name="Sample Rate", items=[
        ("44100", "44.1 kHz", ""), ("48000", "48 kHz", ""), ("96000", "96 kHz", "")
    ], default="48000")
    bit_depth: EnumProperty(name="Format", items=[
        ("PCM16", "16-bit PCM", ""), ("PCM24", "24-bit PCM", ""), ("FLOAT32", "32-bit Float", "")
    ], default="PCM24")
    preview_frame: IntProperty(name="Preview Frame", min=1, max=256, default=1)


def evaluated_geometry(context, objects, space):
    # In local space all objects share ONE reference matrix, never separate origins.
    if isinstance(objects, bpy.types.Object):
        objects = [objects]
    if not objects:
        raise ValueError("Select at least one mesh.")
    depsgraph = context.evaluated_depsgraph_get()
    evaluated_objects = [obj.evaluated_get(depsgraph) for obj in objects]
    if space == "LOCAL":
        try:
            reference_inverse = evaluated_objects[0].matrix_world.inverted()
        except ValueError:
            raise ValueError("The reference object's transform is singular. Use World space or apply a nonzero scale.")
    else:
        reference_inverse = None
    point_blocks, triangles, offset = [], [], 0
    for evaluated in evaluated_objects:
        mesh = evaluated.to_mesh()
        if mesh is None:
            continue
        try:
            mesh.calc_loop_triangles()
            if not mesh.loop_triangles:
                continue
            points = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
            mesh.vertices.foreach_get("co", points)
            points = points.reshape(-1, 3).astype(np.float64)
            transform = evaluated.matrix_world
            if reference_inverse is not None:
                transform = reference_inverse @ transform
            matrix = np.asarray(transform, dtype=np.float64)
            points = points @ matrix[:3, :3].T + matrix[:3, 3]
            point_blocks.append(points)
            triangles.extend(tuple(int(v) + offset for v in t.vertices) for t in mesh.loop_triangles)
            offset += len(points)
        finally:
            evaluated.to_mesh_clear()
    if not triangles:
        raise ValueError("The selected meshes need at least one polygon.")
    points = np.concatenate(point_blocks, axis=0)
    used = np.unique(np.asarray(triangles).reshape(-1))
    return points, triangles, used


def project_mesh(context, obj, settings):
    width, height = int(settings.frame_size), settings.frame_count
    if width * height > MAX_SAMPLES:
        raise ValueError("The requested table is too large.")
    points, triangles, used = evaluated_geometry(context, obj, settings.space)
    basis = np.asarray(AXES[settings.direction], dtype=np.float64)
    projected = points @ basis.T
    # Translate and scale for numerical stability, particularly far from origin.
    lo, hi = projected[used].min(axis=0), projected[used].max(axis=0)
    extent = hi - lo
    scale = float(extent.max())
    if not np.isfinite(scale) or scale <= 0:
        raise ValueError("Mesh has no measurable extent.")
    if min(extent[:2]) <= scale * 1e-7:
        raise ValueError("Mesh has no projected area from this direction; choose another axis.")
    projected = (projected - (lo + hi) * 0.5) / scale
    half = extent / (2 * scale)
    tree = BVHTree.FromPolygons([Vector(v) for v in projected], triangles, all_triangles=True)
    # Samples are pixel centres in an orthographic projection.
    xhalf = half[0] / (1.0 - 2.0 * settings.padding / 100.0)
    xs = ((np.arange(width) + 0.5) / width * 2 - 1) * xhalf
    ys = ((np.arange(height) + 0.5) / height * 2 - 1) * half[1]
    front = float(half[2] + 0.1)
    reach = float(2 * front)
    depth_extent = float(2 * half[2])
    ray_down, ray_up = Vector((0, 0, -1)), Vector((0, 0, 1))
    raw = np.zeros((height, width), dtype=np.float64)
    projection = settings.projection
    wm = context.window_manager
    wm.progress_begin(0, height)
    try:
        for row, y in enumerate(ys):
            for col, x in enumerate(xs):
                if abs(x) > half[0]:
                    continue
                loc, _, _, _ = tree.ray_cast(Vector((x, y, front)), ray_down, reach)
                if loc is None:
                    continue
                if projection in {"MASK", "BOUNDS"}:
                    raw[row, col] = 1.0
                elif projection == "DEPTH":
                    raw[row, col] = (0.15 + 0.85 * np.clip((loc.z + half[2]) / depth_extent, 0, 1)
                                     if depth_extent > 1e-8 else 1.0)
                else:
                    back, _, _, _ = tree.ray_cast(Vector((x, y, -front)), ray_up, reach)
                    if back is not None and depth_extent > 1e-8:
                        raw[row, col] = np.clip((loc.z - back.z) / depth_extent, 0, 1)
            if projection == "BOUNDS":
                hits = np.flatnonzero(raw[row])
                if hits.size:
                    raw[row, hits[0]:hits[-1]+1] = 1.0
            wm.progress_update(row + 1)
    finally:
        wm.progress_end()
    if settings.reverse_frames:
        raw = raw[::-1].copy()
    if settings.reverse_samples:
        raw = raw[:, ::-1].copy()
    return raw


def process_table(raw, settings):
    table = np.array(raw, dtype=np.float64, copy=True)
    if settings.remove_dc:
        table -= table.mean(axis=1, keepdims=True)
    n = table.shape[1]
    if settings.window == "HANN":
        taper = np.hanning(n)
    elif settings.window == "EDGE":
        taper = np.ones(n)
        edge = max(2, int(n * 0.05))
        ramp = np.sin(np.linspace(0, np.pi / 2, edge)) ** 2
        taper[:edge], taper[-edge:] = ramp, ramp[::-1]
    else:
        taper = None
    if taper is not None:
        if settings.remove_dc:
            # Weighted correction preserves both zero mean and the tapered endpoints.
            table -= (table * taper).sum(axis=1, keepdims=True) / taper.sum()
        table *= taper
    if settings.normalise == "FRAME":
        peaks = np.abs(table).max(axis=1, keepdims=True)
        np.divide(table, peaks, out=table, where=peaks > 1e-10)
    elif settings.normalise == "GLOBAL":
        peak = np.abs(table).max()
        if peak > 1e-10:
            table /= peak
    return np.clip(table, -1.0, 1.0).astype(np.float32)


def write_wav(filepath, table, sample_rate, format_name):
    samples = np.asarray(table, dtype=np.float64).ravel(order="C")
    if format_name == "FLOAT32":
        audio = samples.astype("<f4").tobytes()
        code, bits = 3, 32
    elif format_name == "PCM24":
        values = np.rint(samples * 8388607).astype("<i4")
        audio = values.view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
        code, bits = 1, 24
    else:
        audio = np.rint(samples * 32767).astype("<i2").tobytes()
        code, bits = 1, 16
    align = bits // 8
    fmt = struct.pack("<HHIIHH", code, 1, sample_rate, sample_rate * align, align, bits)
    if code == 3:
        fmt += struct.pack("<H", 0)

    def chunk(tag, payload):
        return tag + struct.pack("<I", len(payload)) + payload + (b"\0" if len(payload) % 2 else b"")

    chunks = chunk(b"fmt ", fmt)
    if code == 3:
        chunks += chunk(b"fact", struct.pack("<I", samples.size))
    chunks += chunk(b"data", audio)
    with open(filepath, "wb") as handle:
        handle.write(b"RIFF" + struct.pack("<I", 4 + len(chunks)) + b"WAVE" + chunks)


def set_image(name, rgba):
    h, w = rgba.shape[:2]
    # Always create a new image if the name is already occupied by a user image.
    image = next((im for im in bpy.data.images if im.get("aisjam_btw_preview") == name), None)
    if image is None:
        image = bpy.data.images.new(name, width=w, height=h, alpha=False, float_buffer=True)
        image["aisjam_btw_preview"] = name
    elif tuple(image.size) != (w, h):
        image.scale(w, h)
    image.pixels.foreach_set(np.ascontiguousarray(rgba, dtype=np.float32).ravel())
    image.update()
    return image


def preview_images(raw, table, index):
    # Blender images are bottom-up: frame 1 is the bottom row.
    rows = np.minimum((np.arange(256) * raw.shape[0] / 256).astype(int), raw.shape[0]-1)
    cols = np.minimum((np.arange(512) * raw.shape[1] / 512).astype(int), raw.shape[1]-1)
    view = raw[np.ix_(rows, cols)]
    rgba = np.ones((256, 512, 4), dtype=np.float32)
    rgba[:, :, :3] = view[:, :, None]
    proj = set_image("BTW — Projection", rgba)
    # Selected waveform plot with grid and a continuous line.
    w, h = 1024, 256
    plot = np.ones((h, w, 4), dtype=np.float32)
    plot[:, :, :3] = (0.025, 0.035, 0.045)
    plot[h//2, :, :3] = (0.22, 0.25, 0.28)
    for x in range(0, w, w//8):
        plot[:, x, :3] = (0.09, 0.11, 0.13)
    wave = table[index]
    positions = np.interp(np.linspace(0, len(wave)-1, w), np.arange(len(wave)), wave)
    ys = np.rint((positions + 1) * (h-9)/2 + 4).astype(int)
    for x, y in enumerate(ys):
        prev = ys[max(0, x-1)]
        plot[min(prev, y):max(prev, y)+1, x, :3] = (0.12, 0.85, 0.65)
    wave_image = set_image("BTW — Waveform", plot)
    return proj, wave_image


def get_source(context):
    settings = context.scene.aisjam_btw
    active = context.active_object
    if context.mode != "OBJECT":
        raise ValueError("Switch to Object Mode before generating.")
    if settings.source == "ACTIVE":
        objects = [active] if active is not None and active.type == "MESH" else []
    else:
        objects = sorted((obj for obj in context.selected_objects if obj.type == "MESH"),
                         key=lambda obj: obj.name)
        if active in objects:
            objects.remove(active)
            objects.insert(0, active)
    if not objects:
        raise ValueError("Select at least one mesh object first.")
    return objects


class BTW_OT_preview(bpy.types.Operator):
    bl_idname = "aisjam.btw_preview"
    bl_label = "Generate Preview"
    bl_description = "Generate projection and waveform images in the Image Editor"

    def execute(self, context):
        try:
            obj = get_source(context)
            s = context.scene.aisjam_btw
            raw = project_mesh(context, obj, s)
            table = process_table(raw, s)
            proj, waveform = preview_images(raw, table, min(s.preview_frame, s.frame_count)-1)
            for area in context.screen.areas if context.screen else []:
                if area.type == "IMAGE_EDITOR":
                    area.spaces.active.image = waveform
            if np.max(np.abs(table)) < 1e-8:
                self.report({"WARNING"}, "Preview generated, but table is silent. Try another projection or direction.")
            else:
                self.report({"INFO"}, "Preview images ready in Image Editor: " + proj.name + " / " + waveform.name)
            return {"FINISHED"}
        except (ValueError, RuntimeError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class BTW_OT_export(bpy.types.Operator, ExportHelper):
    bl_idname = "aisjam.btw_export"
    bl_label = "Export Wavetable"
    bl_description = "Export consecutive single-cycle frames as one mono WAV"
    filename_ext = ".wav"
    filter_glob: bpy.props.StringProperty(default="*.wav", options={"HIDDEN"})

    def invoke(self, context, event):
        try:
            obj = get_source(context)
        except ValueError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        s = context.scene.aisjam_btw
        if not self.filepath:
            self.filepath = bpy.path.abspath("//" + bpy.path.clean_name(obj[0].name + ("_and_" + str(len(obj)-1) + "_meshes" if len(obj) > 1 else "")) +
                          "_" + s.direction + "_" + str(s.frame_size) + "x" + str(s.frame_count) + ".wav")
        return ExportHelper.invoke(self, context, event)

    def execute(self, context):
        try:
            obj = get_source(context)
            s = context.scene.aisjam_btw
            table = process_table(project_mesh(context, obj, s), s)
            if np.max(np.abs(table)) < 1e-8:
                self.report({"ERROR"}, "The resulting table is silent. Try a different projection, axis or DC setting.")
                return {"CANCELLED"}
            path = bpy.path.ensure_ext(self.filepath, ".wav")
            write_wav(path, table, int(s.sample_rate), s.bit_depth)
            self.report({"INFO"}, f"Exported {s.frame_count} frames × {s.frame_size} samples")
            return {"FINISHED"}
        except (ValueError, RuntimeError, OSError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class BTW_PT_panel(bpy.types.Panel):
    bl_label = "Bounds to Wavetable"
    bl_idname = "BTW_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Wavetable"

    def draw(self, context):
        layout = self.layout
        s = context.scene.aisjam_btw
        layout.prop(s, "source")
        try:
            objects = get_source(context)
            valid = True
        except ValueError:
            objects = []
            valid = False
        if valid:
            layout.label(text=objects[0].name if len(objects) == 1 else f"{len(objects)} mesh objects selected", icon="MESH_DATA")
        else:
            layout.label(text="Select a mesh in Object Mode", icon="INFO")
        box = layout.box()
        box.label(text="Orthographic Projection")
        for keys in (("PX", "PY", "PZ"), ("NX", "NY", "NZ")):
            row = box.row(align=True)
            for key in keys:
                row.prop_enum(s, "direction", key)
        box.prop(s, "space")
        box.prop(s, "projection")
        box.prop(s, "padding")
        if s.padding < 0:
            box.label(text=f"Horizontal zoom: {1 - 2*s.padding/100:.2f}×")
        if valid and len(objects) > 1 and s.space == "LOCAL":
            box.label(text=f"Local reference: {objects[0].name}")
        if valid and len(objects) > 1 and s.projection == "BOUNDS":
            box.label(text="Bounds fills gaps between meshes", icon="INFO")
        box = layout.box()
        box.label(text="Wavetable")
        box.prop(s, "frame_size")
        box.prop(s, "frame_count")
        box.label(text=f"{int(s.frame_size) * s.frame_count:,} total samples")
        box.prop(s, "reverse_frames")
        box.prop(s, "reverse_samples")
        box.prop(s, "window")
        box.prop(s, "remove_dc")
        box.prop(s, "normalise")
        box = layout.box()
        box.label(text="Preview")
        box.prop(s, "preview_frame")
        if s.preview_frame > s.frame_count:
            box.label(text="Preview uses the last frame", icon="INFO")
        row = box.row()
        row.enabled = valid
        row.operator("aisjam.btw_preview", icon="IMAGE_DATA")
        box.label(text="View BTW images in Image Editor")
        box = layout.box()
        box.label(text="WAV Export")
        box.prop(s, "sample_rate")
        box.prop(s, "bit_depth")
        row = box.row()
        row.enabled = valid
        row.operator("aisjam.btw_export", icon="EXPORT")


CLASSES = (BTW_Settings, BTW_OT_preview, BTW_OT_export, BTW_PT_panel)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.aisjam_btw = PointerProperty(type=BTW_Settings)


def unregister():
    del bpy.types.Scene.aisjam_btw
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
