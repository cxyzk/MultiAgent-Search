"""业务模块层。

每个模块自带 router / service / deps（模型暂时还集中在 app/db/models.py），
目标是可以整体搬走，不需要进别的目录找东西。

依赖方向只能单向：chat → agent → knowledge / skill。
模块之间出现反向 import，说明边界划错了，别用「函数内 import」掩盖。
"""
