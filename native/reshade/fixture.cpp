// Hidden DX11 fixture. Only presents a blank background. Instrument textures
// are drawn separately by the hardware and are never copied onto that surface.
#include <array>
#include <cstdio>
#include <d3d11_1.h>
#include <windows.h>
#include <wrl/client.h>
using Microsoft::WRL::ComPtr;
#define CHECK(call)                                                                                                    \
    do                                                                                                                 \
    {                                                                                                                  \
        HRESULT hr = (call);                                                                                           \
        if (FAILED(hr))                                                                                                \
        {                                                                                                              \
            printf("Failure line %d: %08lx\n", __LINE__, hr);                                                          \
            return 2;                                                                                                  \
        }                                                                                                              \
    } while (0)
int main(int argc, char **argv)
{
    const bool manual = argc > 1 && !strcmp(argv[1], "manual");
    const bool alternate = argc > 1 && !strcmp(argv[1], "alternate");
    const DWORD duration = argc > 2 ? atoi(argv[2]) : 18000;
    WNDCLASSW wc{};
    wc.lpfnWndProc = DefWindowProcW;
    wc.lpszClassName = L"GlassPadFixture";
    wc.hInstance = GetModuleHandle(NULL);
    RegisterClassW(&wc);
    HWND w = CreateWindowExW(WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, wc.lpszClassName, L"GlassPad offline test", WS_POPUP,
                             0, 0, 800, 600, NULL, NULL, wc.hInstance, NULL);
    if (!w)
        return 1;
    DXGI_SWAP_CHAIN_DESC sd{};
    sd.BufferDesc.Width = 800;
    sd.BufferDesc.Height = 600;
    sd.BufferDesc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    sd.BufferCount = 2;
    sd.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
    sd.SampleDesc.Count = 1;
    sd.OutputWindow = w;
    sd.Windowed = TRUE;
    sd.SwapEffect = DXGI_SWAP_EFFECT_DISCARD;
    ComPtr<IDXGISwapChain> swap;
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> ctx;
    CHECK(D3D11CreateDeviceAndSwapChain(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr, 0, nullptr, 0, D3D11_SDK_VERSION,
                                        &sd, &swap, &device, nullptr, &ctx));
    ComPtr<ID3D11DeviceContext1> dc;
    CHECK(ctx.As(&dc));
    ComPtr<ID3D11Texture2D> back;
    CHECK(swap->GetBuffer(0, IID_PPV_ARGS(&back)));
    ComPtr<ID3D11RenderTargetView> bg;
    CHECK(device->CreateRenderTargetView(back.Get(), nullptr, &bg));
    ComPtr<ID3D11RenderTargetView> views[4];
    const char *names[] = {"Right", "Noise", "Aux", "Left"};
    const UINT size[] = {512, 640, 256, 512};
    for (UINT i = 0; i < 4; i++)
    {
        D3D11_TEXTURE2D_DESC t{};
        t.Width = t.Height = size[i];
        t.MipLevels = t.ArraySize = t.SampleDesc.Count = 1;
        if (alternate && i == 3)
            t.SampleDesc.Count = 4;
        t.Format = i == 2   ? DXGI_FORMAT_R16G16B16A16_FLOAT
                   : i == 0 ? DXGI_FORMAT_B8G8R8A8_UNORM
                            : DXGI_FORMAT_R8G8B8A8_UNORM;
        t.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
        ComPtr<ID3D11Texture2D> tile;
        CHECK(device->CreateTexture2D(&t, nullptr, &tile));
        if (!manual && !alternate)
            CHECK(tile->SetPrivateData(WKPDID_D3DDebugObjectName, (UINT)strlen(names[i]), names[i]));
        CHECK(device->CreateRenderTargetView(tile.Get(), nullptr, &views[i]));
    }
    printf("Fixture pid %lu\n", GetCurrentProcessId());
    fflush(stdout);
    const float colors[4][4] = {{0, .75f, 0, 1}, {1, 0, 1, 1}, {0, 0, .75f, 1}, {.75f, 0, 0, 1}};
    const float grey[4] = {.2f, .2f, .2f, 1}, white[4] = {1, 1, 1, 1}, black[4] = {0, 0, 0, 1};
    DWORD started = GetTickCount();
    unsigned frame = 0;
    while (GetTickCount() - started < duration)
    {
        MSG msg;
        while (PeekMessageW(&msg, NULL, 0, 0, PM_REMOVE))
        {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        for (int j = 0; j < 4; j++)
        {
            int i = (j + frame) % 4;
            if (alternate && ((i == 3 && frame % 2) || (i == 0 && !(frame % 2))))
                continue;
            if (i == 2 && GetTickCount() - started >= duration - 2200 && GetTickCount() - started < duration - 1200)
                continue;
            ctx->OMSetRenderTargets(1, views[i].GetAddressOf(), nullptr);
            ctx->ClearRenderTargetView(views[i].Get(), colors[i]);
            const long n = size[i], x = frame % (n - 16);
            D3D11_RECT bottom{0, n / 2, n, n}, marker{x, n / 2 - 8, x + 16, n / 2 + 8};
            dc->ClearView(views[i].Get(), grey, &bottom, 1);
            dc->ClearView(views[i].Get(), white, &marker, 1);
        }
        ctx->OMSetRenderTargets(1, bg.GetAddressOf(), nullptr);
        ctx->ClearRenderTargetView(bg.Get(), black);
        CHECK(swap->Present(0, 0));
        frame++;
        Sleep(10);
    }
    ctx->ClearState();
    printf("Done, %u draws\n", frame);
    return 0;
}
