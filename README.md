# 扣藏 · 戏服义卖木扣成对收拢

童梨戏社的五名道具整理员给义卖筹备戏服余扣套包，台前收银按盖章包号领取。过去手抄尺寸时难兼顾木色和轮廓，一扣答应给两组的情况在盖章前才发现，临扫主副色签也可能颠倒。服务接收模拟木扣实测，后台生成达标候选，按实际色签排除重占并封包。

## 启动

```sh
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl -fsS http://127.0.0.1:18476/health
curl -fsS http://127.0.0.1:18476/openapi.json
```

Nginx 网关、FastAPI 和 PostgreSQL 端口为 18476、19476、17976，Worker 由 Redis 心跳监测。根目录 Compose 管理端口、数据库口令、JWT、演示开关。重复 seed 不改原测量或已装袋。开发修改业务目录后重建。宿主可配置 DATABASE_URL、REDIS_URL、PROJECT_ID 和 JWT_SECRET 后，在 backend 启动 Uvicorn main:app 和 python -m core.queue_worker。数据表见 `backend/migrations`，业务见 `backend/domain`，授权见 `backend/core/access.py`。许可证见 LICENSE。

| 账号 | 演示密码 | 工作 |
|---|---|---|
| admin | admin-hexin-demo | 建盒、封包和审计 |
| operator | operator-hexin-demo | 登记按钮、发候选任务、扫描颜色签和装袋 |
| viewer | viewer-hexin-demo | 核对库存、候选组和盖章包 |

使用 POST /auth/login 获取 Bearer 凭证。主副角色、轮廓和色组在 stock.py 和迁移 010，封包身份在 bags.py 和迁移 030。

## 义卖前台工作剧本

1. 09:00 查询 GET /boxes/BOX-TRIM9/buttons，确认八枚实物签。主色扣 MA-01 的孔距 3.9 mm，宽 24.2 mm。
2. 09:05 用 POST /boxes/BOX-TRIM9/pairs 启动聚类，通过 GET /jobs/{id} 看结果。产生四组；MA-01 可与 AC-01 或 AC-02 配对，MA-04 不出对。
3. 09:15 根据 GET /boxes/BOX-TRIM9/pairs 找到 MA-01 与 AC-01 的候选号，向 POST /boxes/BOX-TRIM9/bags 提交 code、candidate_id、main_tag 和 accent_tag。两个色签颠倒时订单被拦住。
4. 09:20 扫 TAG-M01 和 TAG-A01 完成装包。此时两颗物件已被这一个袋子独占。
5. 09:21 单据上第二候选曾包含 AC-02。再次领用 MA-01 时被拒绝，保留上一袋的原归属。
6. 09:40 管理员 POST /bags/{code}/seal，台前从 GET /bags/{code} 查到封签、两颗实物及其标签。

## 聚类口径

孔距和宽度距离按差值除以 4 mm 和 8 mm 后截在 1，色组和轮廓分别用 0/1 距离，四项取均值为 Gower 距离。用凝聚完整链接树在 0.16 截断。仅相同色组内主副互补的同群按钮出候选，一个候选表按同盒实测数据摘要冻结。装袋核验物件标签、排除同扣重领并保存独占；两种结果都可查。
