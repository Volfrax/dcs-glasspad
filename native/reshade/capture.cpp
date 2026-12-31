// GlassPad DX11 instruments. Only consumes public ReShade add-on events.
// ReShade loads this DLL as GlassPad.addon64 in the DX11 host. Rendering stays
// with the host. The add-on observes public view events and copies only the
// textures requested by one local GlassPad worker (backend/reshade.py).
//
// Lifecycle: start -> viewCreated/bound -> present -> reset/stop.
// Within present: choose -> consume an earlier batch -> produce the next batch.
// Aircraft-specific matching, validation and image encoding run in Python.
#define NOMINMAX
#include <array>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <d3d11.h>
#include <mutex>
#include <reshade.hpp>
#include <unordered_map>
#include <utility>
#include <windows.h>
#include <wrl/client.h>

using Microsoft::WRL::ComPtr;
using namespace reshade;
using Clock = std::chrono::steady_clock;
using U = uint32_t;
using Tex = ComPtr<ID3D11Texture2D>;

static constexpr U side = 2048, stride = side * side * 8, channels = 3, limit = 128;
static constexpr U magic = 0x47503233;
// Shared ABI v3. Change the version and Python structs together if offsets change.
// IDs identify a view lifetime, not a persistent cockpit display. A recycled
// native handle receives a new ID. The optional debug name can be empty.
struct Candidate
{
    U id, size, format;
    U age; // high 16 bits: MSAA sample count, low 16 bits: presents since last bind
    char name[64];
};
struct Header
{
    U signature, version;
    volatile LONG seq; // odd during a producer update, even for a readable snapshot
    volatile U heartbeat; // consumer GetTickCount(), milliseconds modulo 2^32
    volatile U wanted[3]; // consumer-selected IDs in output order, UINT32_MAX pads unused slots
    U actual[3], sizes[3], formats[3]; // published IDs, side lengths and DXGI formats
    U stamp, count; // last complete batch time and number of catalog entries
    U presented, copied, dropped; // counters, copied also serves as frame serial
    U flags; // slot i missing/ambiguous at bit i, unsupported format at bit 3+i
    volatile U config; // consumer changes wanted between odd and even generations
    U applied; // configuration of the last complete batch
    U reserved[8];
    Candidate list[limit];
};
static_assert(sizeof(Candidate) == 80 && offsetof(Header, list) == 128);
// Pixel planes begin at base + slot * stride. Each holds tightly packed rows
// for up to 2048 squared pixels, with eight bytes per pixel in RGBA16F.
static constexpr U base = 16384;
static_assert(sizeof(Header) <= base);
static HANDLE mapping;
static Header *out;
static U nextId = 1;
static std::mutex gate;
static std::atomic_bool armed{false};
static api::device *owner;
static api::swapchain *primary;
static U frame;
// The catalog owns a COM reference only while collecting a selected view.
// The gate protects the catalog across view, bind and presentation callbacks.
struct Entry
{
    Candidate info = {};
    int slot = -1;
    U last = 0;
    Tex live;
    U samples = 1;
    DXGI_FORMAT format = DXGI_FORMAT_UNKNOWN;
};
static std::unordered_map<uint64_t, Entry> catalog;
static U requested[3] = {}, generation = 0;
// A ring entry owns GPU staging resources until a later present can read them.
// All active channels in the entry belong to the same selection generation.
struct Batch
{
    Tex staging[3], resolved[3];
    U ids[3] = {}, sizes[3] = {}, formats[3] = {}, gen = 0;
    int count = 3;
    bool pending = false;
    Clock::time_point when;
};
static Batch ring[3];
static Clock::time_point nextCopy{};

// Create a session-local map for this process and first DX11 device only.
// Reject collisions so an existing mapping cannot supply an unexpected layout.
static void start(api::device *device)
{
    if (device->get_api() != api::device_api::d3d11 || owner)
        return;
    wchar_t key[80];
    swprintf_s(key, L"Local\\GlassPad-DX11-v3-%lu", GetCurrentProcessId());
    mapping = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, base + 3 * stride, key);
    if (!mapping)
        return;
    if (GetLastError() == ERROR_ALREADY_EXISTS)
    {
        CloseHandle(mapping);
        mapping = nullptr;
        return;
    }
    out = (Header *)MapViewOfFile(mapping, FILE_MAP_ALL_ACCESS, 0, 0, base + 3 * stride);
    if (!out)
    {
        CloseHandle(mapping);
        mapping = nullptr;
        return;
    }
    out->version = 3;
    owner = device;
    frame = 0;
    generation = 0;
    out->signature = magic;
}

// Retire pending work on swapchain loss or heartbeat expiry. Keep the map
// open so a later reader can request a new selection on the same device.
static void reset(api::swapchain *chain, bool)
{
    if (chain != primary)
        return;
    armed = false;
    primary = nullptr;
    generation = 0;
    if (out)
    {
        out->config = out->applied = 0;
        out->count = 0;
    }
    for (auto &b : ring)
        b = {};
    std::array<Tex, 3> drop;
    {
        std::lock_guard lock(gate);
        for (auto &[_, e] : catalog)
            if (e.live && e.slot >= 0)
                drop[e.slot].Swap(e.live);
    }
    if (out)
        out->stamp = 0;
}

// Invalidate the signature before releasing the producer view. Other processes
// may still hold a mapped view and must recognize that the source has gone.
static void stop(api::device *device)
{
    if (device != owner)
        return;
    reset(primary, false);
    out->signature = 0;
    owner = nullptr;
    catalog.clear();
    UnmapViewOfFile(out);
    out = nullptr;
    CloseHandle(mapping);
    mapping = nullptr;
}

// Keep this allowlist in step with unpack() in backend/reshade.py.
static bool supported(DXGI_FORMAT f)
{
    switch (f)
    {
    case DXGI_FORMAT_R16G16B16A16_FLOAT:
    case DXGI_FORMAT_R8G8B8A8_TYPELESS:
    case DXGI_FORMAT_R8G8B8A8_UNORM:
    case DXGI_FORMAT_R8G8B8A8_UNORM_SRGB:
    case DXGI_FORMAT_B8G8R8A8_TYPELESS:
    case DXGI_FORMAT_B8G8R8A8_UNORM:
    case DXGI_FORMAT_B8G8R8A8_UNORM_SRGB:
    case DXGI_FORMAT_B8G8R8X8_UNORM:
    case DXGI_FORMAT_B8G8R8X8_TYPELESS:
    case DXGI_FORMAT_B8G8R8X8_UNORM_SRGB:
    case DXGI_FORMAT_R10G10B10A2_UNORM:
    case DXGI_FORMAT_R11G11B10_FLOAT:
        return true;
    default:
        return false;
    }
}

// Read the optional DX11 debug label. A missing label is valid input.
static void identify(Entry &e, ID3D11Resource *r)
{
    UINT len = sizeof(e.info.name) - 1;
    if (SUCCEEDED(r->GetPrivateData(WKPDID_D3DDebugObjectName, &len, e.info.name)))
        e.info.name[len] = 0;
    else
        e.info.name[0] = 0;
}

// Record eligible square render-target views without copying pixels. For MSAA
// the view can specify the typed format required to resolve a typeless resource.
static void viewCreated(api::device *dev, api::resource res, api::resource_usage usage,
                        const api::resource_view_desc &desc, api::resource_view view)
{
    if (dev != owner || usage != api::resource_usage::render_target || !res.handle || !view.handle)
        return;
    auto *raw = reinterpret_cast<ID3D11Resource *>(res.handle);
    D3D11_RESOURCE_DIMENSION dim;
    raw->GetType(&dim);
    if (dim != D3D11_RESOURCE_DIMENSION_TEXTURE2D)
        return;
    auto *texture = static_cast<ID3D11Texture2D *>(raw);
    D3D11_TEXTURE2D_DESC d;
    texture->GetDesc(&d);
    if (d.Width != d.Height || d.Width < 128 || d.Width > side || d.ArraySize != 1 ||
        !(d.BindFlags & D3D11_BIND_RENDER_TARGET) || d.SampleDesc.Count > 16 || desc.texture.first_level != 0)
        return;
    Entry e;
    e.samples = d.SampleDesc.Count;
    e.format = d.Format;
    if (e.samples > 1)
    {
        D3D11_RENDER_TARGET_VIEW_DESC actual = {};
        reinterpret_cast<ID3D11RenderTargetView *>(view.handle)->GetDesc(&actual);
        if (actual.Format != DXGI_FORMAT_UNKNOWN)
            e.format = actual.Format;
    }
    e.info.size = d.Width;
    e.info.format = U(e.format);
    identify(e, raw);
    std::lock_guard lock(gate);
    e.info.id = nextId++;
    catalog.emplace(view.handle, std::move(e));
}

// Forget the view before DX11 can reuse its handle. Release retained COM
// references outside the catalog lock to avoid reentrant destruction.
static void viewGone(api::device *dev, api::resource_view view)
{
    if (dev != owner)
        return;
    Tex release;
    std::lock_guard lock(gate);
    auto it = catalog.find(view.handle);
    if (it == catalog.end())
        return;
    release.Swap(it->second.live);
    catalog.erase(it);
}

// Acquire a live reference only while the application is actually binding the
// view. Release at Present. Never retain a raw texture pointer between frames.
// Remember which views were actually used. Acquire a texture reference only
// for selected slots, and retry debug names that arrived after view creation.
static void bound(api::command_list *cmd, U count, const api::resource_view *views, api::resource_view)
{
    if (!armed.load(std::memory_order_relaxed) || !count || !views || cmd->get_device() != owner)
        return;
    std::lock_guard lock(gate);
    for (U i = 0; i < count; ++i)
    {
        auto it = catalog.find(views[i].handle);
        if (it == catalog.end())
            continue;
        Entry &e = it->second;
        const bool inspect = !e.last || (!e.info.name[0] && frame + 1 - e.last > 120);
        e.last = frame + 1;
        if (!inspect && (e.slot < 0 || e.live))
            continue;
        auto *view = reinterpret_cast<ID3D11RenderTargetView *>(views[i].handle);
        ComPtr<ID3D11Resource> r;
        view->GetResource(&r);
        if (!r)
            continue;
        if (inspect)
            identify(e, r.Get());
        if (e.slot >= 0 && !e.live)
            r.As(&e.live);
    }
}

// Snapshot a stable reader request and publish recently bound candidates.
// A changed selection invalidates the old timestamp. Capture starts on the next
// bind so discarded textures cannot leak into a different output slot.
static void choose(std::array<Tex, 3> &input, U *ids)
{
    std::array<Tex, 3> discard;
    U from[3] = {};
    std::lock_guard lock(gate);
    ++frame;
    U cfg = out->config;
    bool changed = false;
    U pick[3] = {out->wanted[0], out->wanted[1], out->wanted[2]};
    if (!(cfg & 1) && cfg == out->config && generation != cfg)
    {
        generation = cfg;
        changed = true;
        memcpy(requested, pick, sizeof(pick));
        out->stamp = 0;
    }
    U n = 0;
    Entry *best[3] = {};
    bool conflict[3] = {};
    for (auto &[_, e] : catalog)
    {
        if (e.slot >= 0)
        {
            discard[e.slot].Swap(e.live);
            from[e.slot] = e.info.id;
        }
        e.slot = -1;
        if (!e.last || frame - e.last > 180)
            continue;
        if (n < limit)
        {
            e.info.age = ((e.samples & 255) << 16) | (frame - e.last);
            out->list[n++] = e.info;
        }
        for (int i = 0; i < 3; ++i)
        {
            const bool match = generation && requested[i] && e.info.id == requested[i];
            if (match)
            {
                conflict[i] |= best[i] != nullptr;
                best[i] = &e;
            }
        }
    }
    out->count = n;
    out->flags = 0;
    for (int i = 0; i < 3; ++i)
    {
        if (i >= 1 && requested[i] == UINT32_MAX)
            continue;
        if (!best[i] || conflict[i])
        {
            out->flags |= 1u << i;
            continue;
        }
        auto &e = *best[i];
        if (!supported(e.format))
        {
            out->flags |= 8u << i;
            continue;
        }
        e.slot = i;
        ids[i] = e.info.id;
        if (!changed && cfg == generation && from[i] == ids[i])
            input[i].Swap(discard[i]);
    }
}

// Try mapping every active staging texture without waiting on the GPU. If
// one is busy, unmap the others and retry later. Publish pixels and metadata
// only as a complete set. RowPitch can include padding that Python never sees.
static void consume(ID3D11DeviceContext *ctx, Batch &b)
{
    if (b.gen != generation || Clock::now() - b.when > std::chrono::milliseconds(250))
    {
        b.pending = false;
        ++out->dropped;
        return;
    }
    D3D11_MAPPED_SUBRESOURCE maps[3] = {};
    int mapped = 0;
    for (; mapped < b.count; ++mapped)
    {
        auto hr = ctx->Map(b.staging[mapped].Get(), 0, D3D11_MAP_READ, D3D11_MAP_FLAG_DO_NOT_WAIT, &maps[mapped]);
        if (FAILED(hr))
        {
            if (hr != DXGI_ERROR_WAS_STILL_DRAWING)
            {
                b.pending = false;
                ++out->dropped;
            }
            break;
        }
    }
    if (mapped == b.count)
    {
        for (int i = 0; i < b.count; ++i)
        {
            U size = b.sizes[i];
            auto dst = (BYTE *)out + base + i * stride;
            auto src = (const BYTE *)maps[i].pData;
            const U row = size * (b.formats[i] == DXGI_FORMAT_R16G16B16A16_FLOAT ? 8 : 4);
            if (maps[i].RowPitch == row)
                memcpy(dst, src, size * row);
            else
                for (U y = 0; y < size; ++y)
                    memcpy(dst + y * row, src + y * maps[i].RowPitch, row);
        }
        memcpy(out->actual, b.ids, sizeof(b.ids));
        memcpy(out->sizes, b.sizes, sizeof(b.sizes));
        memcpy(out->formats, b.formats, sizeof(b.formats));
        out->applied = b.gen;
        out->stamp = GetTickCount();
        ++out->copied;
        b.pending = false;
    }
    for (int i = 0; i < mapped; ++i)
        ctx->Unmap(b.staging[i].Get(), 0);
}

// Queue GPU copies into a free batch. Reuse matching staging textures and
// resolve multisampled views into single-sample resources before readback.
static void produce(ID3D11DeviceContext *ctx, Batch &b, std::array<Tex, 3> &src, U *ids)
{
    b.count = src[2] ? 3 : src[1] ? 2 : 1;
    for (int j = b.count; j < 3; j++)
        b.ids[j] = b.sizes[j] = b.formats[j] = 0;
    ComPtr<ID3D11Device> dev;
    ctx->GetDevice(&dev);
    for (int i = 0; i < b.count; ++i)
    {
        D3D11_TEXTURE2D_DESC d = {};
        src[i]->GetDesc(&d);
        const bool msaa = d.SampleDesc.Count > 1;
        if (d.Width != d.Height || d.Width > side || d.ArraySize != 1)
            return;
        DXGI_FORMAT fmt = d.Format;
        if (msaa)
        {
            {
                std::lock_guard lock(gate);
                for (const auto &kv : catalog)
                    if (kv.second.info.id == ids[i])
                        fmt = kv.second.format;
            }
            UINT support = 0;
            if (FAILED(dev->CheckFormatSupport(fmt, &support)) || !(support & D3D11_FORMAT_SUPPORT_MULTISAMPLE_RESOLVE))
                return;
        }
        if (!supported(fmt))
            return;
        if (!b.staging[i] || b.sizes[i] != d.Width || b.formats[i] != U(fmt) ||
            msaa != (b.resolved[i].Get() != nullptr))
        {
            D3D11_TEXTURE2D_DESC desc = {};
            desc.Width = desc.Height = d.Width;
            desc.Format = fmt;
            desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
            Tex resolve, staging;
            if (msaa && FAILED(dev->CreateTexture2D(&desc, nullptr, &resolve)))
            {
                ++out->dropped;
                return;
            }
            desc.Usage = D3D11_USAGE_STAGING;
            desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
            if (FAILED(dev->CreateTexture2D(&desc, nullptr, &staging)))
            {
                ++out->dropped;
                return;
            }
            b.staging[i].Swap(staging);
            b.resolved[i].Swap(resolve);
        }
        b.ids[i] = ids[i];
        b.sizes[i] = d.Width;
        b.formats[i] = U(fmt);
    }
    for (int i = 0; i < b.count; ++i)
    {
        auto *srcTex = src[i].Get();
        if (b.resolved[i])
        {
            ctx->ResolveSubresource(b.resolved[i].Get(), 0, srcTex, 0, static_cast<DXGI_FORMAT>(b.formats[i]));
            srcTex = b.resolved[i].Get();
        }
        ctx->CopySubresourceRegion(b.staging[i].Get(), 0, 0, 0, 0, srcTex, 0, nullptr);
    }
    b.gen = generation;
    b.when = Clock::now();
    b.pending = true;
}

// Drive capture from the primary swapchain while the reader is polling.
// The odd/even sequence brackets both the catalog and payload writes so a
// reader racing this callback can discard its partial snapshot and retry.
static void present(api::command_queue *q, api::swapchain *chain, const api::rect *, const api::rect *, U,
                    const api::rect *)
{
    if (!out || !chain || q->get_device() != owner || (primary && primary != chain))
        return;
    if (!out->heartbeat || GetTickCount() - out->heartbeat > 1500)
    {
        if (armed)
            reset(primary, false);
        return;
    }
    armed = true;
    primary = chain;
    std::array<Tex, 3> input;
    U ids[3] = {};
    auto *ctx = reinterpret_cast<ID3D11DeviceContext *>(q->get_native());
    InterlockedIncrement(&out->seq);
    ++out->presented;
    choose(input, ids);
    // A newer staging copy may still be in flight. Don't starve ready older
    // samples by retrying the newest copy every time the GPU is busy.
    Batch *pending[3] = {};
    int n = 0;
    for (auto &b : ring)
        if (b.pending)
        {
            int i = n++;
            while (i > 0 && pending[i - 1]->when < b.when)
            {
                pending[i] = pending[i - 1];
                --i;
            }
            pending[i] = &b;
        }
    for (int i = 0; i < n; ++i)
    {
        const auto serial = out->copied;
        consume(ctx, *pending[i]);
        if (out->copied == serial)
            continue;
        for (int j = i + 1; j < n; ++j)
        {
            pending[j]->pending = false;
            ++out->dropped;
        }
        break;
    }
    auto now = Clock::now();
    if (input[0] &&
        ((requested[1] == UINT32_MAX && requested[2] == UINT32_MAX) ||
         (input[1] && (input[2] || requested[2] == UINT32_MAX))) &&
        now >= nextCopy)
    {
        Batch *freeBatch = nullptr;
        for (auto &b : ring)
            if (!b.pending)
            {
                freeBatch = &b;
                break;
            }
        if (freeBatch)
            produce(ctx, *freeBatch, input, ids);
        else
            ++out->dropped;
        // Sample at up to 45 Hz to avoid phase misses at the 30 Hz receiver.
        const auto period = std::chrono::microseconds(22222);
        nextCopy = (now - nextCopy > period ? now : nextCopy) + period;
    }
    InterlockedIncrement(&out->seq);
}

extern "C" __declspec(dllexport) const char *NAME = "GlassPad DX11";
extern "C" __declspec(dllexport) const char *DESCRIPTION = "Instrument texture source for GlassPad.";
// Register callbacks only. ReShade owns the event lifecycle. Device setup
// and GPU work happen in those callbacks, outside loader initialization.
BOOL WINAPI DllMain(HINSTANCE mod, DWORD reason, LPVOID)
{
    if (reason == DLL_PROCESS_ATTACH)
    {
        if (!reshade::register_addon(mod))
            return FALSE;
        register_event<addon_event::init_device>(start);
        register_event<addon_event::destroy_device>(stop);
        register_event<addon_event::init_resource_view>(viewCreated);
        register_event<addon_event::destroy_resource_view>(viewGone);
        register_event<addon_event::bind_render_targets_and_depth_stencil>(bound);
        register_event<addon_event::present>(present);
        register_event<addon_event::destroy_swapchain>(reset);
    }
    else if (reason == DLL_PROCESS_DETACH)
    {
        reshade::unregister_addon(mod);
    }
    return TRUE;
}
