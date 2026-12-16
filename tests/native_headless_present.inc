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
            // Observe only the per-flight descriptor pools (maxSets is 8192).
            struct PoolProbe {
                PFN_vkGetInstanceProcAddr gipa{};
                PFN_vkGetDeviceProcAddr gdpa{};
                PFN_vkCreateDescriptorPool create{};
                PFN_vkAllocateDescriptorSets allocate{};
                PFN_vkResetDescriptorPool reset{};
                PFN_vkCmdBindIndexBuffer bind_index{};
                std::vector<std::pair<VkDeviceSize, VkIndexType>> index_calls;
                PFN_vkCmdBindVertexBuffers bind_vertex{};
                struct VertexBind {
                    uint32_t first, count;
                    VkDeviceSize second;
                    bool matching_buffers;
                    bool operator==(const VertexBind&) const = default;
                };
                std::vector<VertexBind> vertex_calls;
                PFN_vkCmdSetScissor set_scissor{};
                std::vector<std::array<uint32_t, 4>> scissor_calls;
                PFN_vkCmdPushConstants push_constants{};
                struct ConstantCall {
                    uint32_t size{};
                    std::array<uint8_t, 48> bytes{};
                    bool operator==(const ConstantCall&) const = default;
                };
                std::vector<ConstantCall> constant_calls;
                VkDescriptorPool pools[8]{};
                unsigned created{}, allocated{}, resets{};
                bool is_flight(VkDescriptorPool p) const {
                    for (unsigned i=0;i<created && i<8;++i) if (pools[i]==p) return true;
                    return false;
                }
            };
            static PoolProbe& Probe() { static PoolProbe p; return p; }
            static VKAPI_ATTR VkResult VKAPI_CALL CreatePool(VkDevice d,
                 const VkDescriptorPoolCreateInfo* ci, const VkAllocationCallbacks* cb, VkDescriptorPool* pool) {
                auto& p=Probe(); auto result=p.create(d,ci,cb,pool);
                if (result==VK_SUCCESS && ci->maxSets==8192 && p.created<8) p.pools[p.created++]=*pool;
                return result;
            }
            static VKAPI_ATTR VkResult VKAPI_CALL Allocate(VkDevice d,
                 const VkDescriptorSetAllocateInfo* ai, VkDescriptorSet* sets) {
                auto& p=Probe(); auto result=p.allocate(d,ai,sets);
                if (p.is_flight(ai->descriptorPool) && result==VK_SUCCESS) ++p.allocated;
                return result;
            }
            static VKAPI_ATTR VkResult VKAPI_CALL Reset(VkDevice d,VkDescriptorPool pool,
                 VkDescriptorPoolResetFlags flags) {
                auto& p=Probe(); auto result=p.reset(d,pool,flags);
                if (p.is_flight(pool) && result==VK_SUCCESS) ++p.resets;
                return result;
            }
            static VKAPI_ATTR void VKAPI_CALL BindIndex(VkCommandBuffer cmd, VkBuffer buffer,
                                                        VkDeviceSize offset, VkIndexType type) {
                auto& p=Probe();
                p.index_calls.emplace_back(offset,type);
                p.bind_index(cmd,buffer,offset,type);
            }
            static VKAPI_ATTR void VKAPI_CALL BindVertex(VkCommandBuffer cmd, uint32_t first,
                    uint32_t count, const VkBuffer* buffers, const VkDeviceSize* offsets) {
                auto& p=Probe();
                // The fixture's dedicated first offset filters out overlay/FSR work.
                if (count && offsets[0]==184)
                    p.vertex_calls.push_back({first,count,count>1 ? offsets[1] : 0,
                                              count>1 && buffers[0] && buffers[0]==buffers[1]});
                p.bind_vertex(cmd,first,count,buffers,offsets);
            }
            static VKAPI_ATTR void VKAPI_CALL SetScissor(VkCommandBuffer cmd, uint32_t first,
                    uint32_t count, const VkRect2D* rectangles) {
                auto& p=Probe();
                if (count && (rectangles[0].offset.x==73 || rectangles[0].offset.x==74)) {
                    const auto& r=rectangles[0];
                    if (first!=0 || count!=1) std::abort();
                    p.scissor_calls.push_back({static_cast<uint32_t>(r.offset.x),
                                               static_cast<uint32_t>(r.offset.y),
                                               r.extent.width,r.extent.height});
                }
                p.set_scissor(cmd,first,count,rectangles);
            }
            static VKAPI_ATTR void VKAPI_CALL PushConstants(VkCommandBuffer cmd, VkPipelineLayout layout,
                                                            VkShaderStageFlags stages, uint32_t offset,
                                                            uint32_t size, const void* value) {
                auto& p=Probe();
                if (stages==VK_SHADER_STAGE_ALL_GRAPHICS && offset==0) {
                    PoolProbe::ConstantCall call{size};
                    if (size > call.bytes.size()) std::abort();
                    std::memcpy(call.bytes.data(), value, size);
                    p.constant_calls.push_back(call);
                }
                p.push_constants(cmd,layout,stages,offset,size,value);
            }
            static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL DeviceFn(VkDevice d,const char* name) {
                auto& p=Probe(); auto real=p.gdpa(d,name);
                if (!real) return nullptr;
                if (std::string_view{name}=="vkCmdBindIndexBuffer" && std::getenv("DOT_TEST_INDEX_BINDING")) {
                    p.bind_index=reinterpret_cast<PFN_vkCmdBindIndexBuffer>(real);
                    return reinterpret_cast<PFN_vkVoidFunction>(BindIndex);
                }
                if (std::string_view{name}=="vkCmdBindVertexBuffers" && std::getenv("DOT_TEST_VERTEX_BINDING")) {
                    p.bind_vertex=reinterpret_cast<PFN_vkCmdBindVertexBuffers>(real);
                    return reinterpret_cast<PFN_vkVoidFunction>(BindVertex);
                }
                if (std::string_view{name}=="vkCmdSetScissor" && std::getenv("DOT_TEST_DRAW_SCISSOR")) {
                    p.set_scissor=reinterpret_cast<PFN_vkCmdSetScissor>(real);
                    return reinterpret_cast<PFN_vkVoidFunction>(SetScissor);
                }
                if (std::string_view{name}=="vkCmdPushConstants" &&
                    (std::getenv("DOT_TEST_PUSH_CONSTANTS") || std::getenv("DOT_TEST_PASS_PUSH"))) {
                    p.push_constants=reinterpret_cast<PFN_vkCmdPushConstants>(real);
                    return reinterpret_cast<PFN_vkVoidFunction>(PushConstants);
                }
                if (std::string_view{name}=="vkCreateDescriptorPool") {
                    p.create=reinterpret_cast<PFN_vkCreateDescriptorPool>(real);
                    return reinterpret_cast<PFN_vkVoidFunction>(CreatePool);
                }
                if (std::string_view{name}=="vkAllocateDescriptorSets") {
                    p.allocate=reinterpret_cast<PFN_vkAllocateDescriptorSets>(real);
                    return reinterpret_cast<PFN_vkVoidFunction>(Allocate);
                }
                if (std::string_view{name}=="vkResetDescriptorPool") {
                    p.reset=reinterpret_cast<PFN_vkResetDescriptorPool>(real);
                    return reinterpret_cast<PFN_vkVoidFunction>(Reset);
                }
                return real;
            }
            static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL InstanceFn(VkInstance i,const char* name) {
                auto& p=Probe(); auto real=p.gipa(i,name);
                if (real && std::string_view{name}=="vkGetDeviceProcAddr") {
                    p.gdpa=reinterpret_cast<PFN_vkGetDeviceProcAddr>(real);
                    return reinterpret_cast<PFN_vkVoidFunction>(DeviceFn);
                }
                return real;
            }
            PFN_vkGetInstanceProcAddr Loader() override { Probe().gipa=loader; return InstanceFn; }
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
        const char* mode = std::getenv("DOT_TEST_WAYLAND");
        const bool wayland = mode && std::string_view{mode} == "1";
        struct VideoSession {
            bool active = false;
            ~VideoSession() { if (active) SDL_QuitSubSystem(SDL_INIT_VIDEO); }
        } video;
        if (wayland) {
            video.active = SDL_InitSubSystem(SDL_INIT_VIDEO);
            const char* driver = video.active ? SDL_GetCurrentVideoDriver() : nullptr;
            if (!driver || std::string_view{driver} != "wayland") {
                std::fprintf(stderr, "DOT_WAYLAND_FIXTURE unavailable: expected native Wayland; SDL driver=%s; %s\n",
                             driver ? driver : "(none)", SDL_GetError());
                return 84;
            }
            std::fprintf(stderr, "DOT_WAYLAND_FIXTURE driver=wayland\n");
        }
        std::unique_ptr<KartRecomp::NativeSurface> surface;
        if (wayland) surface = KartRecomp::MakeSdlSurface();
        else surface = std::make_unique<FixtureSurface>();
        auto backend = KartRecomp::CreateVulkanShadowBackend(false, std::move(surface));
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
            if (wayland) SDL_PumpEvents();
            backend->Submit(submit);
            backend->Present(color, 0);
            std::this_thread::sleep_for(std::chrono::milliseconds(160));
        }
        if (wayland) SDL_PumpEvents();
        backend.reset();
        if (wayland) return 0; // headless Vulkan dispatch hooks were not installed
        const auto& p=FixtureSurface::Probe();
        std::fprintf(stderr,"DOT_POOL_PROBE created=%u allocated=%u resets=%u\n",p.created,p.allocated,p.resets);
        if (std::getenv("DOT_TEST_INDEX_BINDING")) {
            constexpr std::pair<VkDeviceSize, VkIndexType> expected[] = {
                {0,VK_INDEX_TYPE_UINT16}, {32,VK_INDEX_TYPE_UINT16},
                {32,VK_INDEX_TYPE_UINT32}, {0,VK_INDEX_TYPE_UINT16},
            };
            if (p.index_calls.size()!=32) return 75;
            for (std::size_t i=0;i<p.index_calls.size();++i) {
                if (p.index_calls[i]!=expected[i%4]) return 76;
            }
            std::fprintf(stderr,"DOT_INDEX_PROBE binds=%zu\n",p.index_calls.size());
        }
        if (std::getenv("DOT_TEST_PUSH_CONSTANTS") || std::getenv("DOT_TEST_PASS_PUSH")) {
            using Call = FixtureSurface::PoolProbe::ConstantCall;
            const bool pass = std::getenv("DOT_TEST_PASS_PUSH") != nullptr;
            auto block = [&](uint8_t first, float factor, float width, float height) {
                Call c{48};
                c.bytes[0] = first;
                if (pass) {
                    c.bytes[12] = first ? 0xa5 : 0;
                    // Independent shader ABI offsets, not derived from DrawPassPush.
                    const float area[]{width, height, 0.f, 0.f};
                    std::memcpy(c.bytes.data() + 24, &factor, sizeof(factor));
                    std::memcpy(c.bytes.data() + 32, area, sizeof(area));
                }
                return c;
            };
            const auto a = block(0, .5f, 854.f, 480.f);
            const auto b = block(1, .5f, 854.f, 480.f);
            const Call expected[]{a, b, Call{4, {7}}, b, pass ? block(1, 2.f, 640.f, 360.f) : a};
            if (p.constant_calls.size()!=40) return 77;
            for (std::size_t i=0;i<p.constant_calls.size();++i) {
                if (p.constant_calls[i]!=expected[i%5]) return 78;
            }
            std::fprintf(stderr, "DOT_PUSH_PROBE writes=%zu full=%zu\n",
                         p.constant_calls.size(), p.constant_calls.size() * 4 / 5);
        }
        if (std::getenv("DOT_TEST_VERTEX_BINDING")) {
            using VertexBind = FixtureSurface::PoolProbe::VertexBind;
            constexpr VertexBind expected[] = {{0,2,192,true},{0,2,200,true},{0,2,192,true}};
            if (p.vertex_calls.size()!=24) return 79;
            for (std::size_t i=0;i<p.vertex_calls.size();++i) {
                if (p.vertex_calls[i]!=expected[i%3]) return 80;
            }
            std::fprintf(stderr,"DOT_VERTEX_PROBE binds=%zu\n",p.vertex_calls.size());
        }
        if (std::getenv("DOT_TEST_DRAW_SCISSOR")) {
            constexpr std::array<uint32_t, 4> expected[] = {
                {73,10,530,240},{73,10,510,240},{74,10,530,240},{73,10,530,240},
            };
            if (p.scissor_calls.size()!=32) return 81;
            for (std::size_t i=0;i<p.scissor_calls.size();++i) {
                if (p.scissor_calls[i]!=expected[i%4]) return 82;
            }
            std::fprintf(stderr,"DOT_SCISSOR_PROBE commands=%zu\n",p.scissor_calls.size());
        }
        if (p.created!=2) return 72;
        const bool fsr = std::getenv("KARTRECOMP_NATIVE_FSR_FLIGHT_SETS") != nullptr;
        const bool allocated = std::getenv("DOT_TEST_ALLOCATED_SET") != nullptr;
        if (p.allocated != ((fsr ? 8u : 0u) + (allocated ? 16u : 0u))) return 73;
        if (p.resets != (fsr || allocated ? 6u : 0u)) return 74;
        if (allocated) std::fprintf(stderr, "DOT_ALLOCATED_SET_PROBE requests=48 new=16 reused=32\n");
        return 0;
    }
