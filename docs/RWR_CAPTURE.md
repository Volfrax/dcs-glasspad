# RWR draw sampling for aircraft developers

Build the add-on with native/reshade/build.cmd using the same SDK as shared
capture. The optional Symbols-v1 map accompanies the ABI 5 instrument map.
Use one sampling worker per simulator PID. Run requests off the UI thread
and only for the active local aircraft. This module supplies draw data.
Aircraft adapters own symbol interpretation, visibility and calibration.

## Discover the draw path

From a Windows backend worker with the simulator PID, call:

    from backend.rwr import Profile, alpha_signature, sample

    report = sample(pid)
    for row in report["candidates"]:
        print(row)

Compare samples with the instrument powered on and off. Discovery counts
pixel shader bindings in slots 0 through 15 over one immediate-context
frame. Each row records source width, height, DXGI format, indexed flag,
vertex or index count, instances, slot and hits. A hit represents a binding,
not an emitter. Check dropped counts before interpreting an empty result.
The first 256 distinct descriptors fit. The guard stops after 40,000 draws.

## Match a local material

Read the installed aircraft material locally. Pass one alpha byte per pixel
in top-down order. For example, given the alpha plane of a 512 by 512 sheet:

    signature = alpha_signature(alpha, 512, 512)
    profile = Profile((("text", signature),), 512, 512,
                      max_vertices=24, multiple=6, indexed_only=True)
    frame = sample(pid, profile)
    for draw in frame["geometry"]:
        decode(draw["sheet"], draw["vertices"], draw["stride"],
               draw["order"], draw["topology"], draw["constants"])

Provide decode in the aircraft adapter. Interpret vertices using the verified
layout and index order. Constants hold up to 128 bytes of VS slot zero.
Validate against multiple known cockpit bearings and flashing states before
publishing labels. Discard ambiguous matches and clear state on mission change.
Keep one profile active to reuse the material cache. A failed lookup backs off
for four seconds. Schedule low-rate requests with at most one outstanding.

## Coverage

One pass accepts up to two same-size sheets. Use separate passes for different
dimensions. The geometry path supports single-instance immediate draws using
static single-slice RGBA8 or BGRA8 sheets. It samples a normalized 256 by 256
alpha grid and compares 64 cell means in both vertical orientations.
Limits per request are 30 candidate sheets and 64 geometry records, each
bounded to 32 KiB of vertices and 4 KiB of indices. Sparse indices beyond
the copied range are rejected. Deferred draws, procedural lines and other
formats require additional validation or another adapter. The Hornet remains
unverified. The module has no automatic aircraft registration.

## Porting checklist

1. Capture several powered and unpowered frames in a local test mission.
   Compare descriptor keys across frames and verify that the capture budget
   was not exhausted before making negative claims.
2. Confirm the candidate sheet and its GPU format. If the game uses a
   compressed sheet or deferred context, extend the shared reader first.
3. Add the aircraft profile and decoder in the aircraft module. Keep DCS
   names, coordinate transforms and symbol meanings out of the shared layer.
4. Compare several live targets against cockpit positions across mission
   reloads and zoom or view changes before enabling the adapter by default.

The shared discovery path ran in a local Hornet session. All three requests
filled the descriptor table, including 512 by 512 DXGI format 77 (BC3)
textures. Their association with the RWR is unconfirmed. The current shared
geometry reader cannot match BC3 alpha, and no Hornet decoder is supplied.
The independent DX11 test verified discovery and geometry for a rectangular
RGBA8 sheet with a non-indexed draw.
