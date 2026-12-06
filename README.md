# Blender Mesh to Wavetable

[← Back to Aisjam's Blender Tools](https://github.com/Aisjam/Blender)

**Aisjam — Bounds to Wavetable** converts evaluated Blender mesh geometry into mono audio wavetables using orthographic projection.

Instead of tracing vertex order, the add-on projects the mesh along one of six axes. Each scanline becomes a single-cycle waveform; successive scanlines form the wavetable.

## Examples — Blender to Vital

Mesh geometry in Blender alongside the resulting wavetable in Vital.

### Sound Design — 3D typography

![Sound Design text mesh and its wavetable in Vital](images/sound-design.webp)

### Polyend Tracker — hardware-inspired mesh

![Polyend Tracker mesh and its wavetable in Vital](images/polyend-tracker.webp)

### Money — scattered coins

![Coin pile mesh and its wavetable in Vital](images/money.webp)

## Installation

1. Download [aisjam_bounds_to_wavetable.py](aisjam_bounds_to_wavetable.py) using GitHub's Raw or Download button.
2. In Blender, open **Edit → Preferences → Add-ons → Install from Disk** and select the Python file.
3. Enable **Aisjam — Bounds to Wavetable**.
4. Select one or more meshes in Object Mode, press **N** in the 3D Viewport and open the **Wavetable** tab.

Requires Blender 4.2 or newer; tested with Blender 4.3.2.

## Workflow

1. Choose **Selected Meshes** to combine the selected geometry, or **Active Mesh** to use a single object.
2. Choose the projection axis (+X, +Y, +Z, −X, −Y, −Z) and **Local** or **World** space. Local uses the active mesh as the reference when multiple meshes are selected.
3. Choose a projection mode and adjust Side Padding. Negative values zoom into the horizontal centre; positive values add empty space.
4. Set the Window Size (samples per frame), frame count, and optional processing.
5. Generate a preview; the Image Editor contains **BTW — Projection** and **BTW — Waveform**.
6. Choose the WAV format and sample rate, then select **Export Wavetable**.

Objects are not joined or modified. Evaluated geometry includes modifiers, and relative transforms are retained.

## Projection modes

| Mode | Description |
| --- | --- |
| Projected Bounds | Fill the span between the outermost projected hits in each row. |
| Silhouette | Preserve visible gaps and holes in the projected footprint. |
| Surface Depth | Map the nearest visible surface depth to amplitude. |
| Depth Span | Map the span between the nearest and farthest surfaces to amplitude. |

For multiple separated objects, Silhouette preserves the gaps while Projected Bounds fills them.

## Side padding and zoom

| Side padding | Horizontal magnification |
| ---: | ---: |
| +25% | 0.5× |
| 0% | 1× |
| −25% | 1.5× |
| −50% | 2× |
| −100% | 3× |
| −200% | 5× |

Negative padding crops around the centre of the shared projection. It does not change the sample count or frame count.

## Export settings

- Window size: 64–4096 samples per frame.
- Frame count: 1–256.
- Optional DC removal, whole-table or per-frame normalisation, Hann or edge-fade windowing, and reverse sample/frame order.
- Mono WAV: 16-bit PCM, 24-bit PCM or 32-bit float.
- Sample rates: 44.1, 48 or 96 kHz.

### Recommended Vital configuration

| Setting | Value |
| --- | --- |
| Window size | 2048 |
| Frame count | 256 |
| Format | 32-bit float |
| Sample rate | 44.1 kHz |
| Channels | Mono |

This produces 524,288 samples in consecutive single-cycle frames. Import as a wavetable, rather than pitch/vocode resynthesis. Set these values in the panel; the add-on's original defaults remain 2048 samples, 64 frames, 48 kHz and 24-bit PCM.

## Changelog

### v1.1.0
- Added multi-object projection without modifying meshes.
- Added Active Mesh / Selected Meshes source selection.
- Added negative side padding for horizontal zoom up to 5×.

### v1.0.0
- Six-axis orthographic projection, four projection modes, waveform previews and WAV export.

---

## Support & Connect

If you find this tool useful, consider giving the repository a ⭐ on GitHub. It helps others discover the project and supports the continued development of free creative tools.

- [Website](https://aisjam.com.au/)
- [GitHub](https://github.com/Aisjam)
- [YouTube — Aisjam](https://www.youtube.com/@Aisjam)
- [YouTube — Aisjam 3D](https://www.youtube.com/@aisjam3D)
- [YouTube — Aisjam Immersive](https://www.youtube.com/@AisjamImmersive)
- [Explore more Blender tools](https://github.com/Aisjam/Blender)

Created by [Aisjam](https://aisjam.com.au/)
