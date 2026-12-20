# 宏观市场看板

[打开看板](https://ycb888.github.io/macro-market-dashboard/) · [市场新闻](https://ycb888.github.io/macro-market-dashboard/market-news.html) · [数据中心](https://ycb888.github.io/macro-market-dashboard/data-center.html)

看板覆盖全球股指、美债、信用利差、商品期货、外汇、美国通胀和就业，以及美国、中国和日本的 OECD 领先指标。行情按市场当地的观测日期展示，采集和发布时间可切换芝加哥时间或北京时间。双轴图只取共同观测日，月度指标按统计期标注。

- 市场风险按标普 500 相对 63 日高点的回撤、VIX 和高收益债利差的 20 日变化等权计分。数据中心列出阈值、各组样本数、后续 5、20、60 个交易日的价格回报及历史数据下载。历史数据可能经过修订，分组统计仅供复盘。
- 美元净流动性按同日美联储总资产减去财政部一般账户与隔夜逆回购余额估算。三者统一为亿美元。标普等权相对强弱按 RSP 与 SPY 复权收盘价之比计算 20 个交易日的变化。
- 经济日历汇总 MarketWatch、美国劳工统计局、美联储与 TreasuryDirect 的发布安排。预期差按实际值减预期值计算。星号代表只有发布后页面列示的预期，未在公布前存档。

市场新闻保留原文和发布时间。媒体报道最多保留最近 7 天的 240 条，官方公告独立保留 95 天。卡片分别显示内容摘要、报道中的价格走势和市场影响。中文机器翻译经数字、单位、常见实体及文本完整性校验，可展开英文简介核对。

## 数据与部署

- 指标来自 [FRED](https://fred.stlouisfed.org/)、[ALFRED](https://alfred.stlouisfed.org/)、[美国财政部](https://home.treasury.gov/resource-center/data-chart-center/interest-rates)、[Yahoo Finance](https://finance.yahoo.com/) 和 [State Street](https://www.ssga.com/us/en/intermediary/etfs/state-street-spdr-sp-500-etf-trust-spy)。FRED 批量采集失败或返回较早的日期时，会核对相同序列的 FRED 公开数据表和单项下载，再检查同口径的备用来源。页面会标明来源。
- GitHub Pages 使用 `main` 根目录。[GitHub Actions](https://github.com/ycb888/macro-market-dashboard/actions/workflows/refresh-data.yml) 在后台采集并发布数据，关闭浏览器后仍会运行。无需聊天任务或网页端令牌。
- 看板首页、市场新闻和数据中心在前台每 5 分钟读取一次已发布的快照。切到后台时暂停，返回时若已到期就立即读取。页面刷新不会触发新的采集任务。
- 新闻快照在采集后直接发布，中文译文随后补充。上线数据写入 `market-news-data` 分支。新闻超过 90 分钟未刷新时，页面显示延迟标记。
- 中文翻译使用 [Argos Translate](https://github.com/argosopentech/argos-translate) 的英中模型，由 GitHub Actions 运行。模型镜像和 CC BY 4.0 署名说明保存在 [model-assets 分支](https://github.com/ycb888/macro-market-dashboard/tree/model-assets)，下载时校验 SHA-256。

## 自动刷新

- 每小时第 17、47 分钟计划正常采集，第 02、32 分钟检查是否需要补跑。GitHub 可能延迟或跳过定时任务。每次运行都根据数据分支里的实际成功时间判断，所有发布任务串行执行。定时任务集中到达时，距上次新闻采集不足 15 分钟会跳过常规采集。
- 检查时，新闻距上次成功采集超过 35 分钟会补跑一次。新闻补跑失败或延迟超过 90 分钟时，Actions 记录异常、芝加哥时间和看板链接。相同采集时间和相同状态只报一次。GitHub 通知取决于个人订阅设置。
- 每项指标独立计时。FRED 或 ALFRED 指标沿用旧值超过 60 分钟，或距上次成功采集超过 13 小时，工作流会在另一台 GitHub 托管的 macOS 机器上运行 [备用采集脚本](scripts/recover_market_data.sh)。它会重新读取数据分支，仅重试仍超时的指标。数据源持续不可用时保留原值和上次成功时间。
- 需要手动运行时，在 Actions 选择 `Refresh market data` → `Run workflow`，使用 `main` 分支。`auto` 采集新闻和到期指标，`news` 只采集新闻，`metrics` 强制采集全部指标。

在项目目录运行 `python3 -m http.server 8000` 可本地查看随站快照。运行 `python3 -m unittest discover -s tests` 检查采集逻辑。
