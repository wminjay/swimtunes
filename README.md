# SwimTunes 🏊

给 Shokz OpenSwim Pro 2 装歌的 Mac 应用:搜索 → 试听 → USB 导入。

双击 `SwimTunes.app` 即用:窗口打开后搜歌、点「试听」立即播放、插上耳机
(USB 挂载为 `SWIM PRO 2`)后一键「导入耳机」,右侧管理耳机曲库。

> 仅供个人学习与自用,请勿分发下载所得的音乐。

## 安装

从 [Releases](../../releases) 下载最新的 `SwimTunes_*.dmg`(Apple Silicon /
arm64),打开后把 SwimTunes 拖进「应用程序」。Release 同时提供 `.sha256`
文件，可用 `shasum -a 256 -c SwimTunes_*.dmg.sha256` 校验下载完整性。

首次打开会提示 **「Apple 无法验证…是否包含恶意软件」**——因为 DMG 是 ad-hoc
签名、未做 Apple 公证(需要 $99/年的 Apple 开发者账号)。**这一步必做一次**,
二选一:

- **终端(最快)**:
  ```sh
  xattr -dr com.apple.quarantine /Applications/SwimTunes.app
  ```
  之后正常双击打开。

- **系统设置**:先双击一次(会被拦),然后打开
  **系统设置 → 隐私与安全性**,滑到底会看到「已阻止 SwimTunes…」,点
  **「仍要打开」** 并验证。
  （macOS 15 Sequoia 起,旧的「右键→打开」已失效,必须走这里或用上面的终端命令。）

## 发布(维护者)

打一个版本 tag 即自动构建 DMG 并挂到 Release:

```sh
git tag v0.2.0 && git push origin v0.2.0
```

GitHub Actions(`.github/workflows/release.yml`,macos-14 runner)会冻结
Python 后端、用 Tauri 打出 DMG、上传到对应 Release。也可在 Actions 页手动触发。

## 架构

```
SwimTunes.app
├── Tauri 壳(Rust, ~10MB):窗口 + 生命周期管理
├── sidecar:PyInstaller 冻结的 FastAPI 后端(内含 musicdl)
└── web/:单文件前端(壳内 WebView 从 tauri:// 本地源加载)
```

- `backend/server.py` — FastAPI:搜索/下载(musicdl)、USB 设备检测、
  qqmusic/ 导入与曲库管理、弹出
- `assets/training/` — 三首随 App 分发的 SwimTunes 原创纯音乐
- `scripts/generate_*training*.py` — 原创训练曲的离线合成与编曲工具
- `web/index.html` — 全部 UI(零依赖单文件,明暗自适应)
- `web-shell/` — 壳的启动页(轮询后端就绪后跳转)
- `src-tauri/` — 壳工程;sidecar 声明在 `tauri.conf.json` 的 `externalBin`
- `design/` — 设计系统组件(与 claude.ai/design 的 SwimTunes 项目同步)

导入前会用 App 内置的 PyAV 校验音频:耳机不支持的 OGG/Opus 等有损格式
转为 320 kbps MP3,不支持的无损格式转为 FLAC;转码失败时禁止复制到耳机。

首页的「节奏训练」内置《长线》《巡航》《浪尖》三首 SwimTunes 原创纯音乐，
分别用于二次腿、四次腿和六次腿训练，可直接试听并导入耳机。App 仍保留泳友
参考曲的检索提示，但只保存歌名、训练标签和来源链接；不从小红书抓取，也不随
安装包分发第三方商业歌曲。腿数是完整划臂周期内的踢腿次数，不等于歌曲拍号，
实际使用时仍需按个人划频试配。

QQ 音乐登录态会在启动时、后台每 60 秒以及搜索/下载前通过官方登录信息接口
校验。确认过期后会删除失效 Cookie、重置音乐客户端并提示重新登录;网络超时
只标记为「待验证」,不会因为临时离线误退出。

## 构建

依赖:Rust(cargo)、`@tauri-apps/cli`(npm -g)、python3、
musicdl 检出(默认 `/Volumes/MBP-Dev/Projects/musicdl`,可用 `MUSICDL_PROJECT` 覆盖)。

```sh
./scripts/build.sh
# 产物: src-tauri/target/release/bundle/macos/SwimTunes.app
```

开发模式(不打包):

```sh
.venv/bin/python backend/server.py   # 后端 + UI 于 http://127.0.0.1:8329
```

## VIP cookies(下载完整歌曲;无则为 60 秒试听版)

- 文件:`~/.config/shokzctl/qq_cookies.txt`,或环境变量 `QQ_MUSIC_COOKIES`
- App 内可扫码登录 QQ 音乐并自动收取会话(WKWebView cookie store)

## 已知边界

- 上传目录必须是耳机的 `qqmusic/`(2026-07-03 实机验证:根目录的文件
  不会进曲库;`qqmusic/` 内的文件 MP3 模式直接可播)
- Wi-Fi 无线导入路径在 macOS 上被固件拒绝(详见 openswim-pro2-capture
  仓库的 CURRENT_STATUS.md),因此本应用走 USB。

## 排障记录

- **启动页一直卡在"首次启动较慢",后端其实正常**:Tauri 启动页在
  `tauri://` 源,fetch 后端 `http://127.0.0.1:8329` 属跨源,后端必须发
  CORS 头(`server.py` 已加 `CORSMiddleware allow_origins=["*"]`,仅本机安全),
  否则浏览器挡住响应、启动页永不跳转。**验证时务必看 app 窗口本身是否跳转,
  不能只用 curl 直连后端**(curl 不受 CORS 限制,会造成"看起来好了"的假象)。
- **首次启动慢/"启动超时"**:未签名的 170MB bundle 首次打开会被 Gatekeeper
  逐文件扫描。`build.sh` 结尾做深度 ad-hoc 签名后冷启动降到约 8 秒;启动页
  等待上限放宽到 180 秒并显示已等待秒数。
- **退出残留后端**:壳退出时 `kill+wait` sidecar,后端另有孤儿看门狗
  (父进程变 launchd 即自杀),两道保险。
- **删除/退出没反应**:Tauri 的 WKWebView 里原生 `window.confirm()` 是 no-op
  (直接返回 false),所以 `if(!confirm())return` 会静默跳过操作。改用页面内
  自定义确认弹窗(`confirmDialog`),不要用原生 confirm/alert/prompt。
- **QQ 登录 / 调用 Rust 命令 "not allowed by ACL"**:主窗口若跳转到远程源
  (http://127.0.0.1:8329),app 自定义命令会被 ACL 拦。改为让主窗口从本地
  `tauri://`(frontendDist=../web)加载 UI,再用 fetch 调后端(CORS 已开),
  本地源才有完整 IPC。
