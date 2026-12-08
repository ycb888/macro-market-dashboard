# 宏观市场看板

[打开看板](https://ycb888.github.io/macro-market-dashboard/) · [市场新闻](https://ycb888.github.io/macro-market-dashboard/market-news.html)

看板覆盖全球股指、美债、信用利差、原油、美国通胀和就业，以及美国、中国和日本的 OECD 领先指标。各指标显示原始观测日期。标普等权相对强弱按 RSP 与 SPY 复权收盘价之比计算 20 个交易日的变化。

市场新闻保留原文和发布时间。卡片分别显示内容摘要、报道中的价格走势和市场影响。中文摘要经数字、单位、常见实体及文本完整性校验。需要复核时显示来源的英文简介。

## 数据与部署

- 指标来自 [FRED](https://fred.stlouisfed.org/)、[ALFRED](https://alfred.stlouisfed.org/)、[美国财政部](https://home.treasury.gov/resource-center/data-chart-center/interest-rates)与 [Yahoo Finance](https://finance.yahoo.com/)。FRED 批量采集失败或返回较早的日期时，会单独补抓，再检查同口径的备用来源。页面会标明来源。
- GitHub Pages 使用 `main` 根目录。GitHub Actions 每半小时尝试采集新闻，指标根据各自上次成功采集的时间更新。失败的指标保留最后的有效值，可在下一次任务中补采。手动运行选择 `metrics` 会立即尝试全部指标。
- 独立监控每小时检查新闻快照。需要时触发补跑，超过 90 分钟时提醒。GitHub 持续无法接通指标源时，监控可用 [备用采集脚本](scripts/recover_market_data.sh) 在另一个执行环境补采并发布。
- 新闻快照在采集后直接发布，中文译文随后补充。上线数据写入 `market-news-data` 分支。新闻超过 90 分钟未刷新时，页面显示延迟标记。
- 中文翻译使用 [Argos Translate](https://github.com/argosopentech/argos-translate) 的英中模型，由 GitHub Actions 运行。模型镜像和 CC BY 4.0 署名说明保存在 [model-assets 分支](https://github.com/ycb888/macro-market-dashboard/tree/model-assets)，下载时校验 SHA-256。

在项目目录运行 `python3 -m http.server 8000` 可本地查看。
