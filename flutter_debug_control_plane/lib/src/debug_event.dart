final class DebugEvent {
  const DebugEvent({
    required this.type,
    required this.sequence,
    required this.payload,
  });

  final String type;

  /// Monotonic sequence assigned by the event bus.
  final int sequence;

  final Map<String, Object?> payload;

  /// Payload fields are emitted at the top level.
  Map<String, Object?> toJson() {
    return <String, Object?>{'type': type, 'sequence': sequence, ...payload};
  }

  @override
  String toString() =>
      'DebugEvent(type: $type, sequence: $sequence, payload: $payload)';
}
