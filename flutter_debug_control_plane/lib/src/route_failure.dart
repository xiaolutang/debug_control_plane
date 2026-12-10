/// A routing error whose status and code are returned to the caller.
final class RouteFailure implements Exception {
  const RouteFailure(this.statusCode, this.code, this.message);

  final int statusCode;

  final String code;

  final String message;

  @override
  String toString() => 'RouteFailure($statusCode, $code: $message)';
}
