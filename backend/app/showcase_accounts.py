"""演示账号：登录用工号或手机号，密码统一。

这份名单是「预置」的，不读真实员工表；演示快捷登录也只认这里的人。
真接公司系统时，换成通讯录同步 + 单点登录即可，页面不用改。
"""

SHOWCASE_PASSWORD = "1123456"

SHOWCASE_ACCOUNTS = [
    {
        "employee_no": "1000000",
        "phone": "13800000000",
        "name": "开发者",
        "role": "developer",
        "email": "developer@showcase.local",
        "hired_at": "2021-03-08",
    },
    {
        "employee_no": "1000001",
        "phone": "13800000001",
        "name": "陈明远",
        "role": "supervisor",
        "email": "supervisor@showcase.local",
        "hired_at": "2020-07-15",
    },
    {
        "employee_no": "1000002",
        "phone": "13800000002",
        "name": "李婷",
        "role": "agent",
        "email": "agent@showcase.local",
        "hired_at": "2023-04-10",
    },
    {
        "employee_no": "1000003",
        "phone": "13800000003",
        "name": "王浩然",
        "role": "agent",
        "email": "agent2@showcase.local",
        "hired_at": "2024-02-19",
    },
    {
        "employee_no": "1000004",
        "phone": "13800000004",
        "name": "周雅",
        "role": "agent",
        "email": "agent3@showcase.local",
        "hired_at": "2025-06-03",
    },
]

# 快捷登录：五个演示账号全放，点一下就直接进对应身份。
QUICK_LOGIN_ACCOUNTS = list(SHOWCASE_ACCOUNTS)
