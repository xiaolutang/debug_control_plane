Pod::Spec.new do |s|
  s.name = 'flutter_debug_control_plane'
  s.version = '0.5.4-rc.1'
  s.summary = 'Flutter bridge for the native debug control plane.'
  s.homepage = 'https://github.com/xiaolutang/debug_control_plane'
  s.license = { :type => 'MIT', :file => '../LICENSE' }
  s.author = 'debug_control_plane contributors'
  s.source = { :path => '.' }
  s.source_files = 'Classes/**/*'
  s.ios.deployment_target = '13.0'
  s.osx.deployment_target = '10.15'
  s.ios.dependency 'Flutter'
  s.osx.dependency 'FlutterMacOS'
  s.swift_version = '5.0'
  s.pod_target_xcconfig = { 'DEFINES_MODULE' => 'YES' }
end
