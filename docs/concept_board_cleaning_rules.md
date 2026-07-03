# 同花顺概念板块清洗规则

## 目标

清洗的目标不是重命名板块，也不是把同花顺概念改造成另一套主观命名体系，而是从全量概念板块中筛出更适合研究、归因和跟踪的板块。

硬约束：

1. 不修改 `concept_name`。
2. 不捏造新的概念名称。
3. 不用“标准主题名”覆盖同花顺原始板块名。
4. 所有清洗判断只新增辅助字段，例如 `classification`、`keep_status`、`is_noise`、`exclude_reason`、`classification_reason`。
5. 原始全量表必须保留，清洗表只能作为下游筛选输入。

## 输出文件

清洗后只输出两个 CSV：

| 输出 | 含义 |
|---|---|
| `ths_concept_boards_realtime_final.csv` | 最终结果记录。包含明确保留和需要复核但未明确删除的板块。 |
| `ths_concept_boards_realtime_deleted.csv` | 被规则判定为不重要或噪声的删除记录。 |

`concept_name` 在两个文件中都保持原样。`review` 不单独输出文件，而是留在最终结果中，通过 `keep_status = review` 标识，避免误删。

## 分类口径

每个板块只新增分类，不改名。

| 分类 | 含义 | 默认处理 |
|---|---|---|
| `industry_theme` | 有明确产业、技术、产品或商业模式含义的板块 | 保留 |
| `policy_event` | 政策、区域改革、国家战略驱动的事件型板块 | 保留或观察 |
| `earnings_event` | 业绩预增、中报预增、扭亏等财报事件线 | 删除 |
| `region_theme` | 纯地域标签，缺少明确产业或政策事件 | 剔除或复核 |
| `trading_state` | 昨日涨停、连板、ST、新股、破净等交易状态标签 | 剔除 |
| `market_attribute` | 指数纳入、融资融券、沪深股通、证金持股等市场属性标签 | 剔除 |
| `capital_operation` | 股权、参股、并购、举牌等资本运作标签 | 删除 |
| `company_concept` | 围绕单一公司、平台或品牌的沾边概念 | 删除 |
| `weak_social_event` | 弱社会标签、泛消费事件、持续性较弱的主题 | 删除 |
| `generic_policy_event` | 泛地域、泛改革、泛政策口号类标签 | 删除 |
| `medical_noise` | 医疗细碎概念、疾病事件、单品标签 | 删除 |
| `weak_agri_food` | 农林食品弱主题、商品价格或供需型标签 | 删除 |
| `weak_service_channel` | 服务、渠道、金融外延等口径不稳定标签 | 删除 |
| `generic_macro_policy` | 宏观政策口号或过泛改革标签 | 删除 |
| `too_broad_old_theme` | 过宽、老化或和主线重复的泛主题 | 删除 |
| `municipal_infra` | 市政基建、环保治理、工程化标签 | 删除 |
| `old_digital_hype` | 旧数字经济炒作概念或退潮互联网主题 | 删除 |
| `oneoff_event_conflict` | 一次性事件、重组、地缘冲突标签 | 删除 |
| `unknown` | 未命中规则 | 复核 |

## 规则优先级

规则按下面顺序执行，前面的结果可以覆盖后面的结果：

1. 人工白名单：明确保留。
2. 人工黑名单：明确剔除。
3. 硬剔除规则：交易状态、指数属性、明显噪声。
4. 二次精简规则：医疗细碎、弱农食、服务渠道、宏观泛政策、过宽老主题、市政基建、旧数字炒作、一次性事件。
5. 产业关键词规则：识别产业主题。
6. 政策事件规则：识别政策或区域事件。
7. 财报事件规则：识别业绩线。
8. 规模规则：根据成分股数量判断过窄或过泛。
9. 兜底规则：未识别进入复核。

## 硬剔除规则

### 交易状态类

命中以下关键词的板块通常不代表可研究的产业主题，默认剔除：

```text
ST板块
退市整理
摘帽
昨日涨停
昨日连板
昨日首板
昨日触板
涨停复制
新股与次新股
高送转
破净股
壳资源
```

处理：

```text
classification = trading_state
is_noise = true
keep_status = exclude
```

### 市场属性类

命中以下关键词的板块通常是资金通道、指数成分、持股属性，不是题材本身，默认剔除：

```text
MSCI
富时罗素
标普道琼斯
沪股通
深股通
融资融券
转融券
证金持股
养老金持股
保险重仓
QFII
同花顺漂亮100
高股息
超级品牌
同花顺出海50
同花顺新质50
同花顺果指数
国家大基金持股
中字头股票
专精特新
人民币贬值受益
共同富裕示范区
```

处理：

```text
classification = market_attribute
is_noise = true
keep_status = exclude
```

## 产业主题规则

命中产业关键词的板块默认保留。只标记分类，不改写名称。

常见关键词：

```text
AI, AIGC, 算力, 大模型, 数据中心, 云计算, 信创, 软件, 数据要素
机器人, 人形机器人, 减速器, 丝杠, 机器视觉, 工业母机
半导体, 芯片, 存储, 光刻胶, 先进封装, Chiplet, 玻璃基板
新能源, 锂电池, 固态电池, 储能, 光伏, 风电, 氢能
低空经济, 商业航天, 卫星导航, 无人机, 军工
创新药, 减肥药, CRO, 医疗器械, 合成生物
消费电子, 汽车电子, 智能驾驶, 车联网
有色, 稀土, 铜, 黄金, 煤炭, 化工
```

处理：

```text
classification = industry_theme
is_noise = false
keep_status = keep
```

## 政策事件规则

政策事件板块不一定是长期产业主线，但有短线研究价值。

关键词：

```text
自贸区
新区
粤港澳
长三角
雄安
海南
西部大开发
一带一路
国企改革
央企改革
中特估
新质生产力
```

处理：

```text
classification = policy_event
is_noise = false
keep_status = keep 或 review
```

如果只是纯地域，例如 `广东板块`、`浙江板块`，且没有政策关键词，则进入 `region_theme`，默认复核或剔除。

以下泛政策/泛地域标签默认删除，除非后续人工白名单覆盖：

```text
自由贸易港
天津自贸区
黑龙江自贸区
西部大开发
新疆振兴
中韩自贸区
长三角一体化
一带一路
雄安新区
福建自贸区
京津冀一体化
上海自贸区
广东自贸区
海峡两岸
深圳国企改革
粤港澳大湾区
横琴新区
```

## 财报事件规则

财报事件不是产业主线，但在短线交易里可能有意义。

关键词：

```text
中报预增
年报预增
业绩预增
扭亏
预亏预减
送转填权
一季报预增
注册制次新股
科创次新股
```

处理：

```text
classification = earnings_event
is_noise = true
keep_status = exclude
```

理由：财报事件、业绩状态和次新状态不作为最终板块池口径，避免和产业主题混在一起。

## 公司概念规则

围绕单一公司、平台或品牌的沾边概念默认删除。这类板块不是稳定产业口径，容易把主题研究变成“沾边标签收集”。

关键词：

```text
拼多多
小红书
快手
长安汽车
华为
小米
特斯拉
比亚迪
腾讯
蚂蚁集团
阿里巴巴
百度
宁德时代
苹果
英伟达
富士康
中芯国际
```

处理：

```text
classification = company_concept
is_noise = true
keep_status = exclude
```

## 弱社会标签规则

弱社会标签、泛消费事件、情绪型概念默认删除。

关键词：

```text
托育服务
赛马概念
特色小镇
网红经济
三胎概念
足球概念
土地流转
家庭医生
露营经济
体育产业
冰雪产业
宠物经济
新型城镇化
乡村振兴
养老概念
供销社
共享单车
```

处理：

```text
classification = weak_social_event
is_noise = true
keep_status = exclude
```

## 二次精简规则

二次精简规则用于继续压缩 `final` 文件里的弱板块。核心原则是：不修改 `concept_name`，只把研究价值弱、口径不稳定、容易和主线重复的板块转入删除记录。

### 医疗细碎概念

疾病、单品、短期卫生事件和过窄医疗标签默认删除，避免和创新药、医疗器械、CRO 等更核心主线重复。

```text
毛发医疗
芬太尼
NMN概念
仿制药一致性评价
消毒剂
青蒿素
流感
肝炎概念
阿尔茨海默概念
幽门螺杆菌概念
医药电商
禽流感
医美概念
辅助生殖
牙科医疗
猴痘概念
眼科医疗
血氧仪
智能医疗
核污染防治
DRG/DIP
```

### 农林食品弱主题

商品价格、供需扰动或消费细分过窄的农林食品标签默认删除。

```text
养鸡
人造肉
猪肉
农业种植
大豆
生态农业
玉米
粮食概念
代糖概念
食品安全
```

### 服务/渠道/金融外延概念

商业模式、渠道、资产或金融外延概念默认删除，避免行业归属漂移。

```text
民营医院
网约车
冷链物流
农村电商
跨境电商
租售同权
物业管理
C2M概念
两轮车
创投
信托概念
独角兽概念
期货概念
```

### 宏观政策泛化概念

宏观政策口号、泛改革标签和映射到个股不够清晰的概念默认删除。

```text
统一大市场
中俄贸易概念
上海国企改革
国企改革
央企国企改革
新型工业化
数字经济
军民融合
数字乡村
```

### 过宽/老化主题

覆盖面过宽、历史上反复炒作、和更清晰产业主线重复的概念默认删除。

```text
文化传媒概念
IP经济(谷子经济)
航运概念
旅游概念
免税店
家用电器
工业互联网
智能家居
人工智能
高端装备
物联网
人脸识别
安防
电力物联网
5G
F5G概念
```

### 市政基建/环保治理

偏工程化、项目化、独立交易解释力不足的市政基建和环保治理标签默认删除。

```text
PPP概念
固废处理
地下管网
装配式建筑
垃圾分类
土壤修复
污水处理
建筑节能
房屋检测
水利
碳交易
碳中和
ETC
智慧政务
智慧城市
PM2.5
智慧灯杆
```

### 旧数字经济炒作概念

退潮互联网、旧数字经济、叙事泛化的概念默认删除，保留更明确的算力、数据中心、AI 应用等核心科技板块。

```text
短剧游戏
NFT概念
网络游戏
手机游戏
Web3.0
虚拟数字人
职业教育
在线教育
电子竞技
ChatGPT概念
元宇宙
互联网金融
区块链
云办公
互联网保险
云游戏
移动支付
虚拟现实
数字货币
```

### 一次性事件/冲突/重组标签

一次性工程事件、重组线、地缘冲突标签默认删除，不放入稳定板块口径。

```text
雅下水电概念
化债概念(AMC概念)
兵装重组概念
中船系
俄乌冲突概念
成飞概念
国产航母
```

统一处理：

```text
classification = 对应二次精简分类
is_noise = true
keep_status = exclude
```

## 规模规则

`company_count` 是判断板块是否过窄或过泛的关键字段。

| 成分股数量 | 判断 |
|---:|---|
| `< 3` | 太窄，进入复核 |
| `3-80` | 合理，优先保留 |
| `81-160` | 偏泛，降低研究分 |
| `> 160` | 太泛，若非人工白名单，进入复核或剔除 |

规模规则不直接改名，只影响 `research_value_score` 和 `keep_status`。

## 打分规则

### 研究价值分 `research_value_score`

满分 100，反映这个板块是否值得长期纳入研究池。

```text
基础分类分：
industry_theme      55
policy_event        45
earnings_event      35
capital_operation   30
company_concept     20
weak_social_event   20
generic_policy_event 20
medical_noise       15
weak_agri_food      20
weak_service_channel 20
generic_macro_policy 20
too_broad_old_theme 20
municipal_infra     20
old_digital_hype    20
oneoff_event_conflict 15
region_theme        25
unknown             25
trading_state       5
market_attribute    5

成分股数量：
3-80                +20
81-160              +10
<3                  +3
>160                +0

事件解释：
drive_event 非空且不是 "--"  +10

龙头识别：
leader_name 非空且不是 "--"   +10

活跃补充：
change_pct > 1       +3
net_inflow_yi > 0    +2
```

### 当日热度分 `daily_heat_score`

满分 100，反映当天交易热度。

```text
涨跌幅 change_pct：
>= 5      40
3-5       32
1-3       22
0-1       12
< 0       0

净流入 net_inflow_yi：
>= 20亿   30
5-20亿    22
0-5亿     12
< 0       0

领涨股 leader_change_pct：
>= 10     20
5-10      14
0-5       8
< 0       0

成分股数量合理性：
3-80      10
81-160    5
其他      0
```

## 最终保留状态

| `keep_status` | 含义 |
|---|---|
| `keep` | 进入清洗后主表 |
| `review` | 进入最终结果，但标记为需要人工复核 |
| `exclude` | 明确噪声，进入删除记录 |

默认规则：

```text
is_noise = true                       -> exclude
research_value_score >= 55            -> keep
daily_heat_score >= 65 且非硬噪声      -> keep
classification in earnings_event      -> exclude
classification in company_concept     -> exclude
classification in weak_social_event   -> exclude
classification in generic_policy_event -> exclude
classification in medical_noise       -> exclude
classification in weak_agri_food      -> exclude
classification in weak_service_channel -> exclude
classification in generic_macro_policy -> exclude
classification in too_broad_old_theme -> exclude
classification in municipal_infra     -> exclude
classification in old_digital_hype    -> exclude
classification in oneoff_event_conflict -> exclude
classification in capital_operation   -> exclude
classification in unknown             -> review
其他                                  -> review
```

## 人工维护建议

后续建议维护两份轻量配置：

```text
manual_whitelist.csv
manual_blacklist.csv
```

字段：

```text
concept_code
concept_name
reason
updated_at
```

注意：人工配置也不改名，只决定保留或剔除。
