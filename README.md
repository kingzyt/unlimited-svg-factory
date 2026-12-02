# Unlimited-SVG 本地工作台（Windows）

把百度 **Unlimited-SVG** 装在本机，用网页或命令行把图片转成可编辑的 SVG。
一份代码同时适配不同显卡的 Windows 主机（8GB 用 4bit，24GB 用 bf16），差异全部走配置，不改代码。

- 模型：<https://huggingface.co/baidu/Unlimited-SVG>（MIT）
- 上游代码：<https://github.com/baidu/Unlimited-SVG>
- 安装教程与踩坑记录：[INSTALL.md](INSTALL.md)

模型规格：3.34B 参数 MoE（64 专家，每 token 激活 6 个 ≈ 0.5B），BF16 权重 6.67GB；
输入 2048×2048 压缩成约 1024 个 vision token，可连续生成 1 万+ token 的 SVG。

---

## 快速开始

```text
双击 start_web.bat          → 启动服务并自动打开 http://127.0.0.1:8000
start_web.bat 8001          → 换端口启动（8000 被占用时）
```

命令行转单张图：

```powershell
.\.venv\Scripts\python.exe infer_svg.py samples\test_sword.png --dtype int4 --preset balanced
```

> 前提：`.venv`、`models/Unlimited-SVG` 已就绪（见 [INSTALL.md](INSTALL.md) 第 4 节）。
> 首次启动不会加载模型；第一张图会先加载（约 20–40 秒），之后常驻复用。

---

## 机器适配：一份代码，不同显卡

所有机器差异集中在 `config/web-settings.json`（**已被 .gitignore，每台机器一份**）：

```json
{
  "dtype": "int4",
  "resolution": 2048,
  "max_new_tokens": 16000,
  "temperature": 0.0
}
```

| 显存 | 建议 `dtype` | 说明 |
| --- | --- | --- |
| 8GB（如 RTX 3060 Ti） | `int4` | 峰值约 3.5GB；bf16 会打满显存并触发 Windows 分页，明显变慢 |
| 12GB 以上（如 RTX 4090） | `bf16` | 官方精度，2048 下视觉编码峰值约 6.4GB |

**没有配置文件时会自动判断**：显存 < 12GiB 默认 `int4`，否则 `bf16`。
也可以直接在网页的设置里改，改完会写回这个文件。

网页端还能逐任务覆盖 `resolution` / `max_new_tokens` / `temperature`。

---

## 目录结构

```
.
├─ app/
│  ├─ main.py              FastAPI：任务队列、取消/重试、设置、下载
│  └─ static/              前端（原生 JS，无构建步骤）
├─ svg_engine.py           推理内核（加载/量化/生成/SVG 校验）
├─ infer_svg.py            命令行入口
├─ scripts/
│  ├─ check_weights.py             只加载权重做完整性检查
│  ├─ fix_safetensors_metadata.py  给权重补 safetensors metadata（必须）
│  └─ prepare_model.py             组装本地模型目录
├─ vendor/hf-code/         模型远程代码（含两处 Windows/8GB 适配补丁）
├─ samples/                测试图
├─ start_web.bat           双击启动（可传端口）
├─ config/
│  └─ web-settings.example.json    配置模板（复制成 web-settings.json）
└─ INSTALL.md              安装教程
```

---

## HTTP 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | GPU / 显存 / 已加载精度 |
| GET/PUT | `/api/settings` | 读取/保存机器默认设置 |
| POST | `/api/jobs` | multipart：`image`、`dtype`、`resolution`、`max_new_tokens`、`temperature` |
| GET | `/api/jobs` | 任务列表（含历史，持久化在 `outputs/jobs/*/job.json`） |
| GET | `/api/jobs/{id}` | 状态：`queued/running/succeeded/failed/cancelled`、token 进度 |
| POST | `/api/jobs/{id}/cancel` | 取消排队或运行中的任务 |
| POST | `/api/jobs/{id}/retry` | 用同样参数重跑 |
| GET | `/api/jobs/{id}/preview` | SVG 预览（CSP sandbox） |
| GET | `/api/jobs/{id}/download` | 下载 SVG |
| GET | `/api/jobs/{id}/raw` | 模型原始输出（排查截断） |

安全：只监听 `127.0.0.1`，Host / Origin 必须是本机（**任意端口**）。

> 命令行调用示例：
> `curl -F "image=@samples/test_sword.png" -F "dtype=int4" -F "resolution=2048" -F "max_new_tokens=4000" http://127.0.0.1:8000/api/jobs`

---

## 已知限制

- 只支持 NVIDIA + CUDA（引擎启动时会检查 BF16 支持），没有 CPU 兜底。
- `int8` 量化在本模型的 MoE 上不可用（张量维数限制），请用 `int4` 或 `bf16`。
- 权重必须先用 `scripts/fix_safetensors_metadata.py` 补 metadata，否则加载报 `'NoneType' object has no attribute 'get'`。
- 8GB 卡上 `bf16 + 2048` 峰值约 8.2GB，会走 WDDM 分页：能跑但慢，日常用 `int4`。
- 复杂照片容易被简化，适合出「原稿」再人工修；文字/细线还原优于大面积渐变。

---

## 许可

模型权重与上游代码：MIT（Baidu）。本仓库的部署与 web 代码同以 MIT 释出。
