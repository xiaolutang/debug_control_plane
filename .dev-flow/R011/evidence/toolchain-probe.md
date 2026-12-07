# R011 鸿蒙空宿主环境验证

在 Mac 临时目录使用 `fvm spawn ohos/3.41.10-ohos-1.0.1 create --no-pub --platforms=ohos --org dev.r011.fixture` 生成 r011_probe，离线 pub get 退出 0。HDC 连接目标 127.0.0.1:5555，shell uname -m 为 aarch64。

`flutter build hap --debug --no-pub` 完成 Hvigor 后因生成工程没有配置调试签名而退出 1，磁盘生成 entry-default-unsigned.hap，SHA-256 为 222a6369090381b7b48e1aeb27c4db81d9334424e43aba3bf5f7e77b15d90437。归档内 Flutter 库条目为 ['libs/arm64-v8a/libflutter.so']。

经标准 HDC 安装该测试 HAP，返回 install bundle successfully。aa start 启动 dev.r011.fixture.r011_probe/EntryAbility 返回 start ability successfully。随后卸载本次安装的同名包，返回 uninstall bundle successfully。该结果只适用于当前开发目标；签名发布及 R011 插件页面回显另行验证。
