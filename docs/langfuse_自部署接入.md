# Langfuse 自部署接入（可观测实操 · 窗口B）

> 目标：本机 docker 起 Langfuse，让 Dify Agent 的调用链路导出到 Langfuse，
> 你能真部署、真看 trace、真讲"踩过啥坑"。这同时覆盖 LangSmith 同类知识
> （面试可说"我用 Langfuse 自部署做过可观测，LangSmith 是同类商业版"）。
>
> ⚠️ 诚实提醒：以下 env 变量名以**官方文档为准**，Dify / Langfuse 版本迭代可能改名，
> 跑前对照官方 docker-compose 与 Dify  tracing 文档核对一遍。

## 一、起 Langfuse（六容器）

> 🔁 **复用提示（2026-08-27 实机核对）**：本机 `e:\ai-testing-learning\langfuse_fresh\` 已是**正在运行**的六容器部署（web / worker / redis / postgres / clickhouse / minio 全 `Up`，`http://localhost:3000` 返回 200）。**直接复用，别重新部署**——重装会 `down` 掉持久卷、丢 trace 数据、重拉镜像、重生成密钥，纯亏。若某天停了，进该目录 `docker compose up -d` 即可重启。
> ⚠️ **别用下面 step 2 的占位块覆盖 `langfuse_fresh/.env`**：那份 `.env` 已是当前版变量名（`SALT` / `ENCRYPTION_KEY`）+ 真实密钥；step 2 块是"全新部署"模板，且写的是旧版名 + `<你的…>` 占位符，覆盖即报废。

1. 取官方 docker-compose（含 web / api / worker / postgres / redis / clickhouse / minio 等）：
   ```bash
   curl -O https://raw.githubusercontent.com/langfuse/langfuse/main/docker-compose.yml
   # 或去 github.com/langfuse/langfuse/releases 下载对应版本
   ```
2. 建 `.env`（至少；**变量名以你下载的 compose 为准，当前版用 `SALT` + `ENCRYPTION_KEY`**）：
   ```env
   # 当前版变量名（与 langfuse_fresh/.env 一致）；旧版才是 LANGFUSE_SALT / LANGFUSE_SECRET_KEY
   SALT=replace_with_random                       # openssl rand -hex 32
   ENCRYPTION_KEY=replace_with_random             # openssl rand -hex 32
   DATABASE_URL=postgresql://postgres:postgres@db:5432/postgres
   ```
   > 仅"全新部署"才需要这一条；**复用 langfuse_fresh 时跳过，它的 .env 已配好。**
3. 启动：
   ```bash
   docker compose up -d
   ```
4. 浏览器开 `http://localhost:3000` → 注册账号 → 建 project → 拿
   **Public Key / Secret Key / Host**（Host 填 `http://localhost:3000`）。

## 二、Dify 配导出（不改 ai-eval-kit）

> ⚠️ **两种接法，优先用 UI 法**（Dify 1.14.x 官方当前推荐，免重建、零停机）：
> 打开你的 Agent 应用 → 左侧 **Monitoring** → **Tracing** → 选 **Langfuse** → 填
> **Public Key / Secret Key / Host** → 保存，状态变 `started` 即生效。
> 注意 Host 填 `http://host.docker.internal:3000`（**不是 localhost**——Dify 后端跑在容器里，
> 它的 localhost 指向自己；host.docker.internal 才指回宿主机上的 Langfuse）。

### 备选：全局 env 法（旧版 / 平台级，需重建）
Dify 通过 OpenTelemetry 把 trace 发 Langfuse，在 Dify 根目录 `.env`
（`D:\dify-main\docker\.env`，它会被 api/worker 容器经 env_file 加载，compose 第 68 行 `- ./.env`）追加：
```env
LANGFUSE_TRACING_ENABLED=true
# 变量名是 LANGFUSE_HOST，不是 LANGFUSE_BASE_URL；跨 compose 用 host.docker.internal
LANGFUSE_HOST=http://host.docker.internal:3000
LANGFUSE_PUBLIC_KEY=pk-lf-xxxx
LANGFUSE_SECRET_KEY=sk-lf-xxxx
```
改完必须重建（restart 不重载 .env）：
```bash
cd D:\dify-main\docker
docker compose down && docker compose up -d
```

## 三、验证

1. 在 Dify 对 Agent 提几个问题（物流/退换货/转人工）。
2. 回 Langfuse UI → 看是否出现 trace：每步调了哪些工具、耗时、token、是否漏调。
3. 把"慢在哪步 / 漏调哪步"截图，当面试排查案例（你 8-26 已有 72.8s 超慢、题4 多步漏调素材，正好可视化）。

## 四、常见坑（面试能答的）

- trace 不显示：.env 没重建 / Host 填错（容器间用服务名或宿主机 IP，非 localhost 若跨网络命名空间）。
- **v4 拒收 v3 数据（本机实测踩过，2026-08-27）**：Langfuse 若部署为 v4（`langfuse/langfuse:4`），而 Dify 1.14.1 的 tracing 走旧版 `/api/public/ingestion`，v4 默认 `events_only` 模式会直接 `Rejected 1 event(s) from the legacy /api/public/ingestion endpoint ... runs in events_only mode. These events were not stored`，Tracing 页永远空。Dify 侧其实正常（日志有 `new tracing_instance`），数据发到了但被 v4 扔掉。修复：在 Langfuse 的 web+worker 加 `LANGFUSE_MIGRATION_V4_WRITE_MODE=dual` 并重启 langfuse-web/langfuse-worker（已写进 `e:\ai-testing-learning\langfuse_fresh\.env` 和对应 compose）。**只有重启后新发的请求才会进 trace，历史对话不会回溯。**
- 成本统计偏差：Langfuse 按 token 估算，和真实账单有出入。
- 私有化数据不出网、不训练（对企业是卖点，对个人是合规安心）。
- 和 LangSmith 区别：Langfuse 开源自部署免费；LangSmith 自部署要 Enterprise license + K8s 重基建，个人不现实。

## 五、收尾

- 验证完截图存档到 `docs/` 或笔记，面试直接翻。
- 清理：不用时 `docker compose down` 省资源；别把 Key 提交 Git。
