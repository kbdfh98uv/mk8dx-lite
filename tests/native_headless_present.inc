    // SPDX-License-Identifier: GPL-3.0-or-later
    if (std::getenv("DOT_HEADLESS_PRESENT_FIXTURE")) {
        struct FixtureSurface final : KartRecomp::NativeSurface {
            void* library{};
            PFN_vkGetInstanceProcAddr loader{};
            ~FixtureSurface() override { if (library) dlclose(library); }
            bool Open(bool) override {
                library = dlopen("libvulkan.so.1", RTLD_NOW | RTLD_LOCAL);
                if (library) loader = reinterpret_cast<PFN_vkGetInstanceProcAddr>(
                    dlsym(library, "vkGetInstanceProcAddr"));
                return loader != nullptr;
            }
            PFN_vkGetInstanceProcAddr Loader() override { return loader; }
            std::vector<const char*> InstanceExtensions() override {
                return {VK_KHR_SURFACE_EXTENSION_NAME, VK_EXT_HEADLESS_SURFACE_EXTENSION_NAME};
            }
            VkSurfaceKHR Create(VkInstance instance) override {
                auto create = reinterpret_cast<PFN_vkCreateHeadlessSurfaceEXT>(
                    loader(instance, "vkCreateHeadlessSurfaceEXT"));
                VkHeadlessSurfaceCreateInfoEXT info{};
                info.sType = VK_STRUCTURE_TYPE_HEADLESS_SURFACE_CREATE_INFO_EXT;
                VkSurfaceKHR surface{};
                return create && create(instance, &info, nullptr, &surface) == VK_SUCCESS
                    ? surface : VK_NULL_HANDLE;
            }
            void Size(uint32_t& w, uint32_t& h) override { w = 640; h = 360; }
        };
        auto backend = KartRecomp::CreateVulkanShadowBackend(false, std::make_unique<FixtureSurface>());
        if (!backend) return 71;
        using namespace Core::NvnHost;
        TextureDesc color{};
        color.pool = 1;
        color.target = 1;
        color.width = 320;
        color.height = 180;
        color.format = 37;
        color.valid = true;
        auto list = std::make_shared<std::vector<Command>>(2);
        (*list)[0].op = Op::SetRenderTargets;
        (*list)[0].MutableEx().colors.push_back(color);
        (*list)[1].op = Op::ClearColor;
        (*list)[1].rgba[0] = 0.125f;
        (*list)[1].rgba[1] = 0.75f;
        (*list)[1].rgba[2] = 0.25f;
        (*list)[1].rgba[3] = 1.0f;
        const SubmitData submit{{&(*list)[0], &(*list)[1]}, {list}};
        for (int i = 0; i < 8; ++i) {
            backend->Submit(submit);
            backend->Present(color, 0);
            std::this_thread::sleep_for(std::chrono::milliseconds(160));
        }
        backend.reset();
        return 0;
    }
