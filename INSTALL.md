# Unlimited-SVG 本地安装教程（Windows · RTX 3060 Ti 8GB）

> ## ⚠️ 先读这一段
>
> 本文是 **2026-12-01 在 `G:\unlimited-svg` 这台机器上的一次真实安装记录**，不是通用安装手册。
>
> - 里面的**版本号、镜像地址、显存数字、耗时**都只对这台机器成立；
> - **最重要的一条：所有参数（4bit / 2048 / 16000 token …）都必须按你自己显卡的
>   显存和速度重新定，不能照搬本文。** 本文的配置只是「8GB 卡怎么活下来」的一个解，
>   不是推荐值，更不是上限。详见第 9 节；
> - 换一台机器（甚至换个网络、换个驱动版本）都要**重新确认**，不能照抄；
> - 上游代码随时会改，**动手前先按第 1 节复查官方信息**，以官方 README 为准；
> - 本文把「官方说什么」和「我们怎么取舍」分开写，便于判断哪些结论会过期。

---

## 0. 本文能帮你什么

- 复现同款环境（Windows 10 + 单卡 8GB + Python 3.12）时少走弯路；
- 换新机器时知道**该先查什么、该验证什么**（见第 10 节清单）；
- 出问题时按「症状 → 原因 → 处理」定位（见第 6 节）。

本文**不**保证：你的显卡能跑、你的网络能下、上游版本没变。

尤其注意：**本文出现的每一个参数都是本机约束下的产物**。显存更大、带宽更好、或换了上游版本，
合理的配置就会完全不同——请按第 9 节的方法为你的卡重新定参数，而不是复制粘贴。

---

## 1. 原始信息来源（动手前必须复查）

| 来源 | 链接 | 用来确认什么 |
| --- | --- | --- |
| HuggingFace 模型卡 | <https://huggingface.co/baidu/Unlimited-SVG> | 模型定位、许可证（MIT）、推理示例、官方依赖版本 |
| 模型卡原始 README | <https://huggingface.co/baidu/Unlimited-SVG/raw/main/README.md> | 上面页面的纯文本版，便于核对命令 |
| HF 文件清单 API | <https://huggingface.co/api/models/baidu/Unlimited-SVG?blobs=true> | 文件列表、**权重精确字节数**、参数量、LFS sha256 |
| GitHub 仓库 | <https://github.com/baidu/Unlimited-SVG> | 与 HF 同步的说明、后续更新 |
| 技术博客 | <https://unlimited-svg.github.io/> | 设计动机、2048→1024 vision token 的说法 |
| 在线 Demo | <https://unlimited-svg.github.io/demo/> | 效果参考（ZeroGPU 环境，不代表本地速度） |
| ModelScope 镜像 | <https://modelscope.cn/models/baidu/Unlimited-SVG> | 国内下载权重（比 HF 快） |
| ModelScope 文件 API | `https://www.modelscope.cn/api/v1/models/baidu/Unlimited-SVG/repo/files?Revision=master&Root=` | 确认镜像里有哪些文件 |
| PyTorch wheel 索引 | <https://download.pytorch.org/whl/cu124> | 官方 CUDA 12.4 wheel 列表 |
| 清华 PyPI 镜像 | <https://pypi.tuna.tsinghua.edu.cn/simple> | 普通 Python 包加速 |

**官方明确写了的限制（原文）**：

> Run from the repository root on x86-64 Linux with `uv`, a compatible NVIDIA
> driver, and a free BF16-capable GPU.

也就是说 **官方只支持 Linux + NVIDIA**。本文的 Windows 原生跑通属于「非官方路径」，
能跑通靠的是第 7 节的两处代码修补。

**官方给出的 Linux 安装命令（原样摘录，注意它是 `.venv-svg-hf/bin/python` 这种 Linux 路径）**：

```bash
uv venv .venv-svg-hf --python 3.12
uv pip install --python .venv-svg-hf/bin/python \
  torch==2.6.0 torchvision==0.21.0 transformers==4.46.3 tokenizers==0.20.3 \
  safetensors==0.8.0 pillow==13.0.0 einops==0.8.2 addict==2.4.0 \
  easydict==1.14 accelerate==1.16.0 requests==2.34.2 \
  huggingface_hub==0.36.0
```

> 复查要点：**torch / transformers / tokenizers 的版本是强绑定的**，上游改版本时这里要跟着改。
> 我们这次全部按官方 pin 安装，没有自作主张升级。

**从 HF API 读到的关键事实（2026-12-01）**：

- 权重文件 `model-00001-of-000001.safetensors`，`size = 6672547088` 字节（6.67GB）
- `safetensors.parameters.BF16 = 3336106240`（≈3.34B 参数）
- LFS `sha256 = 50b172bc0f6537cb5c941f3fd0e449e0a96758f2dafde79d42799c648f818cdc`
- `config.json`：12 层、hidden 1280、10 头 MHA（**不是 MLA**）、64 路由专家 + 2 共享专家、每 token 激活 6 个、词表 129280
- 视觉侧：SAM-ViT-B + CLIP-L，2048 输入最终产出 **1024 个 vision token**

这些数字后面全部要用来做「显存够不够」的判断，不能拍脑袋。

---

## 2. 本机环境快照

| 项目 | 值 | 怎么查的 |
| --- | --- | --- |
| 系统 | Windows 10 专业版 19045 | `Get-CimInstance Win32_OperatingSystem` |
| CPU / 内存 | i7-12700F（12C20T）/ 64GB | `Win32_Processor`、`TotalVisibleMemorySize` |
| GPU | RTX 3060 Ti **8GB** | `nvidia-smi` |
| 驱动 / CUDA | 596.49 / CUDA 13.2 | `nvidia-smi` |
| Python | 3.12.2（`D:\Program Files\Python312`） | `python --version` |
| uv | `D:\Program Files\Python312\Scripts\uv.exe` | `Get-Command uv` |
| PowerShell | **只有 5.1，没有 pwsh 7** | `Get-Command pwsh` 失败 |
| WSL | 已启用但**没有发行版** | `wsl -l -v` 报 `WSL_E_DEFAULT_DISTRO_NOT_FOUND` |
| 磁盘 | C: 剩 **1.9GB**、D: 5.8GB、G: 117GB、E: U 盘 137GB | `Get-Volume` |
| 代理 | Clash 系统代理 `127.0.0.1:7890`，无外部控制端口 | 注册表 `Internet Settings` + 端口探测 |
| GPU 桌面占用 | **5.5GB / 8GB**（Chrome、游戏、微信、向日葵） | `nvidia-smi` |

### 2.1 本机实测网络（这段决定后面所有下载策略）

| 源 | 单连接速度 | 备注 |
| --- | --- | --- |
| ModelScope（权重） | **3.4 MB/s** | 国内最快，6 个连接并行**没有**提升 |
| HuggingFace | 0.7 MB/s | 小文件够用，权重不现实 |
| hf-mirror | 0.37 MB/s | 比 HF 还慢 |
| download.pytorch.org | 0.1–1.0 MB/s | 波动大，且会被限速 |
| mirrors.aliyun.com（pytorch） | 0.2–0.5 MB/s | 并行能到 1.6，但持续下会掉速 |
| mirrors.nju.edu.cn/pytorch | 0.3–0.85 MB/s | 路径是 `/pytorch/whl/`，不是 `/pytorch-wheels/` |
| registry.npmmirror.com | ~1 MB/s | 用来判断「链路本身还行」 |
| 走 Clash 代理 | 没有改善 | 换出口也没用 |

**结论：这台机器的公网带宽在高峰期只有 3–4MB/s，且大文件下载会被限速。
所有「下载慢」的问题都不是镜像选错，而是链路本身。** 换机器必须先重测这一项。

> 本次安装总耗时约 3 小时，其中约 2 小时在等下载（权重 6.67GB + torch wheel 2.4GB）。
> 网络好的机器可以压缩到 20 分钟以内。

---

## 3. 安装前的 7 个判断

1. **官方只支持 Linux，要不要上 WSL？**
   本机 WSL 没有发行版、C 盘只剩 1.9GB，装发行版要额外 10GB 且要重装整套 Linux 栈。
   → 选择 **Windows 原生 + 打补丁**。如果新机器 C 盘宽裕、又追求吞吐，WSL + vLLM 是更快的路线。

2. **装在哪？**
   C 盘 1.9GB 装不下（torch wheel 2.5GB + 权重 6.7GB）。→ 全部放 `G:\unlimited-svg`，
   并把 `HF_HOME` / `TMP` / `TEMP` / `UV_CACHE_DIR` / `PIP_CACHE_DIR` 全部指到 G 盘。

3. **权重从哪下？**
   HF 0.7MB/s → 6.67GB 要 2.6 小时；ModelScope 3.4MB/s → 约 35 分钟。
   → **权重走 ModelScope，模型代码/配置走 HF**（ModelScope 镜像里没有 `trust_remote_code` 需要的 `.py`）。

4. **torch 从哪下？**
   PyPI 的 Windows `torch` 是 **CPU-only**，必须用 `download.pytorch.org/whl/cu124` 的 `+cu124` wheel。
   官方源被限速后改用阿里云 / 南大镜像的同一文件。

5. **显存够不够？**
   8GB 卡、桌面已占 5.5GB。bf16 权重 6.2GB（2048 下峰值实测 8.2GB，会打满并分页变慢）；
   4bit 只要 1.9GB。
   → 主用 **int4**；bf16 只用于确认画质上限。

6. **2048 输入能不能跑？**
   算一下：SAM 全局注意力会物化 `(1,12,16384,16384)` 的 rel-pos 偏置，
   bf16 下约 **6.4GB**——和 LLM 权重叠加必然 OOM。→ 必须改代码（见第 7 节）。

7. **Windows 上有哪些坑？**
   `torch.compile`/Triton 不可用、`pwsh` 不存在、脚本里的 stderr 会被 PowerShell 当错误中止、
   GBK 控制台编码。→ 逐个规避（见第 6 节）。

---

## 4. 分步安装

以下命令都以项目根目录 `G:\unlimited-svg` 为例；换机器时把路径换成你的。

### 4.1 建目录与虚拟环境

```powershell
$root = 'G:\unlimited-svg'
foreach ($d in '.cache\uv','.cache\pip','.cache\huggingface','.tmp','models\Unlimited-SVG','samples','outputs','scripts','app','app\static','logs') {
  New-Item -ItemType Directory -Force -Path (Join-Path $root $d) | Out-Null
}
$env:UV_CACHE_DIR = "$root\.cache\uv"
uv venv "$root\.venv" --python 3.12
```

> 注意：`uv` 是独立可执行文件，**不在 venv 里**。后续要用
> `uv pip install --python "$root\.venv\Scripts\python.exe" ...`，
> 而不是 `python -m uv`（本机第一次就踩了这个坑）。

### 4.2 安装 PyTorch（CUDA 12.4）

官方 pin：`torch==2.6.0`、`torchvision==0.21.0`，索引 `https://download.pytorch.org/whl/cu124`。

```powershell
# 方式 A：官方源（慢）
uv pip install --python "$root\.venv\Scripts\python.exe" `
  --index-url https://download.pytorch.org/whl/cu124 `
  torch==2.6.0 torchvision==0.21.0

# 方式 B：下好 wheel 再本地装（本机采用，镜像见 2.1）
#   torch-2.6.0+cu124-cp312-cp312-win_amd64.whl      2532302369 字节
#   torchvision-0.21.0+cu124-cp312-cp312-win_amd64.whl  约 5.9MB
uv pip install --python "$root\.venv\Scripts\python.exe" `
  "$root\.cache\wheels\torch-2.6.0+cu124-cp312-cp312-win_amd64.whl" `
  "$root\.cache\wheels\torchvision-0.21.0+cu124-cp312-cp312-win_amd64.whl"
```

**安装后必须验证**（这一步能提前发现 80% 的环境问题）：

```powershell
& "$root\.venv\Scripts\python.exe" -c "import torch,torchvision; print(torch.__version__, torchvision.__version__); print('cuda', torch.cuda.is_available(), torch.version.cuda); print(torch.cuda.get_device_name(0))"
# 期望：2.6.0+cu124 0.21.0+cu124 / cuda True 12.4 / NVIDIA GeForce RTX 3060 Ti
```

### 4.3 安装 Python 依赖

```powershell
uv pip install --python "$root\.venv\Scripts\python.exe" `
  --index-url https://pypi.tuna.tsinghua.edu.cn/simple `
  transformers==4.46.3 tokenizers==0.20.3 accelerate safetensors `
  "huggingface_hub>=0.26,<1.0" pillow einops addict easydict requests tqdm `
  "numpy<2" bitsandbytes fastapi "uvicorn[standard]" python-multipart
```

> **顺序很重要**：先装 torch，再装依赖。本机顺序反了，`accelerate` 把 `torch==2.15.0+cpu`
> 当依赖装了进来，后来又重装一次 CUDA 版，白下 200MB、多花 20 分钟。

本机最终版本：`transformers 4.46.3`、`tokenizers 0.20.3`、`accelerate 1.16.0`、
`huggingface_hub 0.36.2`、`numpy 1.26.4`、`pillow 13.0.0`、`bitsandbytes 0.50.2`、`sympy 1.13.1`。

### 4.4 下载模型权重（ModelScope）

```powershell
# 单连接即可（并行无提升）；支持断点续传
curl.exe -L -C - --retry 20 --retry-delay 3 --retry-all-errors `
  -o "$root\models\Unlimited-SVG\model-00001-of-000001.safetensors" `
  "https://modelscope.cn/api/v1/models/baidu/Unlimited-SVG/repo?Revision=master&FilePath=model-00001-of-000001.safetensors"
```

**下完立刻核对两件事**：

```powershell
(Get-Item "$root\models\Unlimited-SVG\model-00001-of-000001.safetensors").Length
# 必须等于 6672547088（这个数字来自 HF 文件清单 API，不是猜的）

& "$root\.venv\Scripts\python.exe" "$root\scripts\prepare_model.py" --sha256
# 期望：[ok] sha256 verified（50b172bc...）
```

> 本机教训：我曾经按「2.4GB」估算 torch wheel 大小并写死 `--total`，结果截断了 111MB，
> `pip install` 报 `unable to locate the end of central directory record`。
> **所有大文件长度都必须从 HTTP 头或官方 API 取，不要估算。**

### 4.5 从 HF 补齐模型代码

权重之外，`trust_remote_code` 需要的文件 ModelScope 的文件列表里当时**没有**（只有权重和配置），
要从 HF 取：

```text
config.json  configuration.json  processor_config.json
configuration_deepseek_v2.py  conversation.py  deepencoder.py
modeling_deepseekv2.py  modeling_unlimitedsvg.py
special_tokens_map.json  tokenizer.json  tokenizer_config.json
model.safetensors.index.json  LICENSE
```

```powershell
& "$root\.venv\Scripts\python.exe" "$root\scripts\prepare_model.py"
# 会把 vendor\hf-code\ 下的文件复制/校验到 models\Unlimited-SVG\
```

> 这一步是「组装」而不是「下载」：`vendor\hf-code\` 是代码的**唯一真源**，
> 第 7 节的补丁也改在这里，`prepare_model.py` 再同步到模型目录。

### 4.6 修复 safetensors metadata（否则加载必失败）

**症状**：

```
AttributeError: 'NoneType' object has no attribute 'get'
```

**原因**：官方这个 shard 的 safetensors 头里没有 `__metadata__`，
`transformers` 读 `metadata.get("format")` 时炸了。官方 README 的绕法是
「把 6.7GB 全量 state_dict 读进内存」（`low_cpu_mem_usage=False`），代价是内存翻倍。

**本机做法**：只重写 JSON 头，张量字节原样搬运（safetensors 的 `data_offsets`
是**相对 payload 起点**的，所以挪动头部偏移不变）：

```powershell
& "$root\.venv\Scripts\python.exe" "$root\scripts\fix_safetensors_metadata.py" `
  "$root\models\Unlimited-SVG\model-00001-of-000001.safetensors"
# [ok] model-00001-of-000001.safetensors now carries metadata (2710 tensors verified)
```

脚本会：写入 `{"format":"pt"}` → 原子替换 → 用 safetensors 自己复读校验张量数 →
留一个 `.reheadered.json` 标记（之后 `prepare_model.py --sha256` 会跳过原哈希校验）。

### 4.7 验证权重与架构

```powershell
& "$root\.venv\Scripts\python.exe" "$root\scripts\check_weights.py"
```

期望输出（本机实际）：

```
missing: 1 ['model.vision_model.embeddings.position_ids']   ← 无害的 buffer
unexpected: 0
mismatched: 0
params: 3.336 B
```

`position_ids` 是 CLIP 的位置 id 缓存，缺失不影响推理。

---

## 5. 跑通第一张图

```powershell
# 命令行：显式用 4bit（8GB 卡日常配置）
& "$root\.venv\Scripts\python.exe" "$root\infer_svg.py" `
  "$root\samples\test_sword.png" --dtype int4 --preset balanced --overwrite

# 或者直接用网页：双击 start_web.bat，打开 http://127.0.0.1:8000
```

> 本机第一次跑 512 分辨率时，模型只画了白色剪影——**低于训练分辨率会明显退化**，
> 不要用 512 判断模型好坏，直接用 1024/2048。
>
> 网页第一次生成会先加载模型（约 20–40 秒），之后常驻复用。

---

## 6. 本机踩到的坑（症状 → 原因 → 处理）

| # | 症状 | 原因 | 处理 |
| --- | --- | --- | --- |
| 1 | `No module named uv`（在 venv 里） | uv 是独立二进制 | 直接用 `uv.exe pip install --python .venv\Scripts\python.exe` |
| 2 | `uv` 显示 `Downloading torch (2.4GiB)` 但 20 分钟没动静 | pytorch.org 被限速 | 杀掉，改从阿里云/南大镜像下 wheel |
| 3 | 下载进度一直是 0.00% | Windows 上长期打开的文件，目录里的大小更新滞后 | 用分块下载（`dl_chunks.py`）让文件频繁关闭；或用网卡计数器判断真实速度 |
| 4 | `pip install` 报 `unable to locate the end of central directory record` | 我按估算的 `--total` 截断了 wheel | 用 HEAD 取真实 `Content-Length`（2532302369），补下尾部 111MB |
| 5 | `AttributeError: 'NoneType' object has no attribute 'get'` | safetensors 缺 metadata | 4.6 节重写头 |
| 6 | 8bit 量化报 `Only two or three dimensional matrices are supported` | MoE 前向把张量 reshape 成 bnb 不支持的维数 | **改用 4bit** |
| 7 | 4bit 报 `masked_scatter_: expected self and source to have same dtypes` | embedding 与图像特征 dtype 不一致 | 给 `masked_scatter_` 的源加 `.to(inputs_embeds.dtype)` |
| 8 | 2048 直接 OOM | SAM rel-pos 偏置 6.4GB | 逐头计算补丁（第 7 节） |
| 9 | bf16 只有 7.6 tok/s，GPU 利用率 90% 但功耗仅 63W | 显存打满触发 WDDM 分页 + 64 专家小算子调度开销 | 用 4bit（36 tok/s） |
| 10 | PowerShell 脚本一跑就停，只留一行 transformers 警告 | `$ErrorActionPreference='Stop'` 把 Python 的 stderr 当成终止错误 | 启动脚本改成 `'Continue'` |
| 11 | `pwsh` 命令不存在 | 本机只有 PowerShell 5.1 | 用 `start_web.bat`；必要时 `powershell -ExecutionPolicy Bypass -File` |
| 12 | `.bat` 里中文乱码 | 文件是 UTF-8、控制台是 GBK(936) | bat 存成 **GBK** 并加 `chcp 936` |
| 13 | `Invoke-RestMethod -Form` 报参数不存在 | PowerShell 5.1 没有 `-Form` | 测试上传改用 `curl.exe -F` |
| 14 | 临时文件写满 C 盘 | `tempfile` 默认用系统 TEMP | `UNLIMITED_SVG_TMP` / `TMP` 指到 G 盘 `.tmp` |

---

## 7. 为 8GB 显存做的两处代码修改

补丁在 `vendor\hf-code\`，由 `prepare_model.py` 同步到 `models\Unlimited-SVG\`。
**重新下载官方代码会覆盖它们，换机器时要么保留本仓库的 vendor 目录，要么重打补丁。**

### 7.1 4bit 的 dtype 修复（`modeling_unlimitedsvg.py`）

```python
# 原版
inputs_embeds[idx].masked_scatter_(images_seq_mask[idx].unsqueeze(-1).cuda(), images_in_this_batch)
# 修改后
inputs_embeds[idx].masked_scatter_(images_seq_mask[idx].unsqueeze(-1).cuda(),
                                   images_in_this_batch.to(inputs_embeds.dtype))
```

### 7.2 2048 视觉编码的逐头注意力（`deepencoder.py::Attention.forward`）

原来一次性算所有头的 rel-pos 偏置：`(1, 12, 16384, 16384)` ≈ 6.4GB（bf16）。
改成 `H*W > 4096` 时**一次只算一个头**（约 537MB），12 个头顺序做，数学完全等价。

效果：2048 全分辨率视觉峰值从 6.4GB 降到约 1.1GB，整机峰值 3.8GB。

> 这两处都是**针对本机显存**的取舍。如果新机器有 24GB 显存，完全可以不打 7.2 的补丁，
> 用官方原始实现；7.1 只有用 4bit 时才需要。

---

## 8. 本机实测结果（供对照，不是承诺）

| 配置 | 图片 | 输出 token | 耗时 | 峰值显存 |
| --- | --- | --- | --- | --- |
| 2048 + int4 + GPU | 剑 | 730 | 21 s | 3.8 GB |
| 2048 + int4 + GPU | 角色 | 673 | 19.5 s | 3.8 GB |
| 2048 + int4 + GPU | 城市照片 | 15052 | 426 s | 3.8 GB |
| 1024 + int4 + GPU | UI 面板 | 779 | 21.6 s | 2.8 GB |
| 2048 + bf16 + GPU | 剑 | 601 | 27 s | 8.2 GB（分页） |
| 1024 + bf16 + CPU | 剑 | 663 | 79 s | – |

（这些是本机实测，换卡后请重测。）

---

## 9. 参数必须按你的显卡来定（不要照搬本文）

> **这一节是本文最重要的部分。**
> 第 8 节的每个数字都是「RTX 3060 Ti 8GB + 桌面已占 5.5GB」的解，不是通用推荐值。
> 你的卡显存更大、带宽更高、或者上游改了实现，合理配置就会完全不同。
> **不要因为本文写 int4 就以为 int4 永远最优，也不要因为本文写 2048/16000 就照抄。**

### 9.1 先搞清楚每个参数在为什么买单

本仓库把「机器参数」和「工作量」分开：`dtype` 属于机器，`resolution` / `max_new_tokens`
属于每张图的工作量。

| 参数 | 主要影响 | 调大的代价 | 调小的代价 |
| --- | --- | --- | --- |
| `dtype`（bf16/int4） | 权重显存与吞吐：bf16 6.2GB / int4 1.9GB | bf16 占 3 倍显存，且在本模型上**反而更慢**（见 9.4） | int4 有量化误差（本机样本肉眼难辨，但不等于没有） |
| `resolution`（1024/2048） | vision token 数：1024→约 256 个，2048→约 1024 个 | 视觉算力与显存上升（未打逐头补丁时 2048 需要 6.4GB 偏置） | 低于训练分辨率会明显退化（本机 512 只剩白色剪影） |
| `max_new_tokens` | KV cache 上限，约 **60KB/token**（12 层×10 头×128 维×K/V×bf16），16k ≈ 1GB | 显存线性涨；跑不完时整段时间白费 | 复杂图会被截断（本机城市照片要 15000+） |
| `temperature` | 输出随机性 | 高温可能产生乱笔画 | 0 对图标/UI/CAD 最稳 |

**先算账再选配置**：把「权重 + KV + 视觉峰值 + 桌面占用」加起来，别超过可用显存，
否则 Windows 通常不报错，而是**分页变慢**（本机 bf16 在 2048 下峰值 8.2GB 就吃过这个亏）。
注意区分两件事：本机 bf16 只有 7.6 tok/s 而 int4 有 36 tok/s，**主因是 MoE 小算子的调度开销，
不完全是分页**——所以「显存够大」也不必然意味着该用 bf16，仍要实测。

### 9.2 按显存档位的「起点」建议（不是结论）

下表是按显存账推出来的**起点**，没有在其它卡上验证过，请当作第一次尝试的方向。
本仓库启动时会**自动**按显存选默认值（< 12GiB → int4，否则 bf16），下表是手工覆盖时的建议：

| 可用显存（扣掉桌面占用后） | 起步配置 | 说明 |
| --- | --- | --- |
| 4–8GB | `int4` + 2048 + 已打逐头补丁 | 本机场景，峰值约 3.8GB |
| 10–16GB | 可试 `bf16` + 2048（先测速度） | 原始视觉峰值约 6.4GB + 权重 6.2GB，需留意 |
| 20–24GB | `bf16` + 2048，官方原版代码 | 不需要补丁；但仍建议对比一次 int4 的速度 |
| ≥ 40GB | `bf16` + 2048，可加大 `max_new_tokens` | 官方目标环境 |

### 9.3 用 4 步测出你这张卡的真实参数

```powershell
# 1) 先看真实可用显存（总显存 ≠ 可用显存）
nvidia-smi --query-gpu=memory.total,memory.used --format=csv
& .\.venv\Scripts\python.exe -c "import torch; print('free GiB', round(torch.cuda.mem_get_info()[0]/1024**3,2))"

# 2) 用最小配置跑通一张，记录 tokens / 秒 / 峰值显存（CLI 会直接打印）
& .\.venv\Scripts\python.exe .\infer_svg.py samples\test_sword.png `
    --dtype int4 --resolution 1024 --max-new-tokens 4000 --overwrite

# 3) 单变量往上加：先加分辨率，再加输出长度
& .\.venv\Scripts\python.exe .\infer_svg.py samples\test_sword.png `
    --dtype int4 --resolution 2048 --max-new-tokens 8000 --overwrite

# 4) 把测出来的值写回机器配置与预设（见 9.5）
```

**判断「参数是否合理」的标准不是显存剩多少，而是**：跑得完 + 峰值显存留 15% 余量 +
速度你能接受。留余量是因为 Windows 桌面随时会多占一点显存。

### 9.4 四个反直觉的实测结论（别凭直觉选参数）

1. **显存大 ≠ 该用 bf16**。本机 bf16 只有 7.6 tok/s，int4 是 36 tok/s。瓶颈是 64 个专家的
   逐专家小 GEMM 调度开销（GPU 利用率 90%、功耗仅 63W），不是显存。**大卡也先测 int4 再决定。**
2. **2048 不一定比 1024 慢**。本机 2048 是 21 秒、1024 是 20 秒——解码占大头，视觉 token
   从 256 涨到 1024 几乎不额外花钱，但细节明显更好。
3. **`max_new_tokens` 不是保险越大越好**。KV 线性增长，而且一旦 OOM，前面跑的时间全白费；
   按图片类型分档（图标 1000–2000、复杂场景 12000–20000）比统一设 30000 更实用。
4. **量化不是越狠越好**。本模型 int8 直接不可用（MoE 张量维数限制），int4 是「能用」的下限，
   不是「最优」。上游若支持了新的量化方案，应当重新评估。

### 9.5 改参数要改哪些地方

| 文件 | 位置 | 说明 |
| --- | --- | --- |
| `config/web-settings.json` | 整份 | **每台机器一份**，已被 gitignore；网页里改设置会写回这里 |
| `infer_svg.py` | `PRESETS` 字典 | CLI 的 `--preset`（只含 resolution / max_new_tokens） |
| `app/main.py` | `default_web_settings()` | 没有配置文件时的默认值（按显存自动选 dtype） |

> 两台机器共用同一份代码：**只改各自机器的 `config/web-settings.json`，不要改代码。**

---
## 10. 换一台新机器：检查清单

> 下面每一条都是「本机结论可能不成立」的地方，**逐条确认后再动手**。

### 10.1 先查官方有没有变（最重要）

- [ ] 打开 <https://huggingface.co/baidu/Unlimited-SVG>，看 README 的 **Inference** 小节：
      torch / transformers / tokenizers 版本是否还是这一组？
- [ ] 是否还写着「x86-64 Linux only」？有没有出 Windows 支持？
- [ ] 权重文件是否换了（文件名、字节数、sha256）？
- [ ] 是否新增了官方量化、vLLM、GGUF 方案？有的话优先用官方方案，不要用本文的补丁。
- [ ] GitHub 仓库有没有新 issue 提到同样的坑（metadata、量化、2048 OOM）。

### 10.2 再查硬件与环境

- [ ] `nvidia-smi`：显存多少？桌面已占多少？（**可用显存 ≠ 总显存**）
- [ ] 驱动版本是否支持所选 CUDA（本机 cu124 + 驱动 596 可用，但不保证所有组合）
- [ ] Python 是否为 3.12（官方 pin 的 wheel 是 `cp312`）
- [ ] 磁盘：新机器要预留 **≥15GB**（torch 2.5 + 权重 6.7 + venv 1 + 缓存/输出）
- [ ] 是否有 `pwsh`？没有就用 `powershell.exe` 或 `.bat`
- [ ] 是否需要 WSL/vLLM 路线（Linux 原生支持，吞吐更高）

### 10.3 再测网络

- [ ] 分别测 HF、ModelScope、pytorch 官方源、你打算用的镜像的**实际速度**
- [ ] 是否需要代理？代理是否反而更慢？
- [ ] 大文件下载是否会被限速（本机就很明显）

### 10.4 再定参数（这一步不能省）

- [ ] 按 **第 9 节** 的方法重新测，**不要沿用本文的 4bit / 2048 / 16000**
- [ ] 记录新机器的峰值显存与 tok/s（写进本机笔记，或用 `config/web-settings.json` 锚定）
- [ ] 把测出来的值写回 `infer_svg.py::PRESETS` 与 `app\server.py::presets`
- [ ] 确认峰值显存留了 ≥15% 余量（Windows 桌面占用会波动）

> 第 9.2 节的「按显存档位起步」只是方向，第 8 节的数字是 8GB 卡的结果，不是目标值。

### 10.5 装完必做的验证

```powershell
# 1) CUDA 可用
& .\.venv\Scripts\python.exe -c "import torch; print(torch.__version__, torch.cuda.is_available())"
# 2) 权重完整（字节数 / metadata 标记）
& .\.venv\Scripts\python.exe .\scripts\prepare_model.py --sha256
# 3) 架构匹配（missing / unexpected / 参数量）
& .\.venv\Scripts\python.exe .\scripts\check_weights.py
# 4) 一张图跑通，CLI 会打印 tokens / 秒 / 峰值显存
& .\.venv\Scripts\python.exe .\infer_svg.py samples\test_sword.png --dtype int4 --preset balanced --overwrite
# 5) 起网页，确认 /api/health 与一次真实任务
.\start_web.bat
#    浏览器打开 http://127.0.0.1:8000 → 拖一张图 → 看是否出 SVG
```

**最关键的是第 4、5 步**：本机的 3.8GB / 36 tok/s 只是参考，
换机器后请用同一张图重新记录「tokens / 秒 / 峰值显存」，再决定 `config/web-settings.json` 里的值。

---

## 11. 版本与文件核对

| 组件 | 本机版本 | 来源 |
| --- | --- | --- |
| Python | 3.12.2 | 系统安装 |
| torch / torchvision | 2.6.0+cu124 / 0.21.0+cu124 | 官方 README 指定 |
| transformers / tokenizers | 4.46.3 / 0.20.3 | 官方 README 指定 |
| accelerate / hf_hub | 1.16.0 / 0.36.2 | 官方 README 指定 |
| bitsandbytes | 0.50.2 | 本次为 4bit 额外添加（官方未要求） |
| 权重 | 6,672,547,088 字节，sha256 `50b172bc...` | HF API |
| 模型目录 | 14 个文件（13 小文件 + 1 权重） | `prepare_model.py` 输出 |

---

## 12. 参考链接汇总

- 模型卡 <https://huggingface.co/baidu/Unlimited-SVG>
- 模型 README 原文 <https://huggingface.co/baidu/Unlimited-SVG/raw/main/README.md>
- HF 文件清单 API <https://huggingface.co/api/models/baidu/Unlimited-SVG?blobs=true>
- GitHub <https://github.com/baidu/Unlimited-SVG>
- 技术博客 <https://unlimited-svg.github.io/>
- 在线 Demo <https://unlimited-svg.github.io/demo/>
- ModelScope 镜像 <https://modelscope.cn/models/baidu/Unlimited-SVG>
- PyTorch cu124 索引 <https://download.pytorch.org/whl/cu124>
- 阿里云 PyTorch 镜像 <https://mirrors.aliyun.com/pytorch-wheels/cu124/>
- 南大 PyTorch 镜像 <https://mirrors.nju.edu.cn/pytorch/whl/cu124/>
- 清华 PyPI 镜像 <https://pypi.tuna.tsinghua.edu.cn/simple>

---

*本文记录于 2026-12-01/02，机器：Windows 10 · i7-12700F · 64GB · RTX 3060 Ti 8GB · `G:\unlimited-svg`。
再强调一次：这是**本机快照**，新机器请按第 10 节重新确认。*
