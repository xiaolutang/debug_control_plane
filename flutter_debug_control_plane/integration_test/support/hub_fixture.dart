/// Hub address passed by the acceptance coordinator to the native test host.
class HubFixture {
  final Uri hubUrl;

  HubFixture({String url = const String.fromEnvironment('HUB_URL')})
      : hubUrl = Uri.parse(url) {
    if ((hubUrl.scheme != 'ws' && hubUrl.scheme != 'wss') ||
        hubUrl.host.isEmpty) {
      throw ArgumentError.value(url, 'HUB_URL', 'Expected a WebSocket address');
    }
  }
}
