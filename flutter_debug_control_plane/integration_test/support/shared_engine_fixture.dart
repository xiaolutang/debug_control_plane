import 'dart:convert';
import 'dart:io';

enum SharedEngineOperation { create, detach, confirmTerminated }

enum SharedEngineError {
  unknownEngine,
  unexpectedAttachment,
  alreadyCreated,
  unknownAttachment,
  alreadyDetached,
  notDetached,
}

class SharedEngineCommand {
  const SharedEngineCommand(this.operation, this.engine, [this.attachment]);
  final SharedEngineOperation operation;
  final String engine;
  final int? attachment;

  Map<String, Object?> toJson() => {
        'operation': operation.name,
        'engine': engine,
        if (attachment != null) 'attachment': attachment,
      };
}

class SharedEngineReply {
  SharedEngineReply.fromJson(Map<String, dynamic> json)
      : operation =
            SharedEngineOperation.values.byName(json['operation'] as String),
        engine = json['engine'] as String,
        attachment = json['attachment'] as int?,
        error = json['error'] == null
            ? null
            : SharedEngineError.values.byName(json['error'] as String);

  final SharedEngineOperation operation;
  final String engine;
  final int? attachment;
  final SharedEngineError? error;
}

// A fresh host allocates monotonically increasing attachment IDs per name.
const _create = SharedEngineOperation.create;
const _detach = SharedEngineOperation.detach;
const _confirm = SharedEngineOperation.confirmTerminated;
typedef _Case = (SharedEngineCommand, int?, SharedEngineError?);
const _cases = <_Case>[
  (SharedEngineCommand(_create, 'A'), 1, null),
  (SharedEngineCommand(_create, 'B'), 1, null),
  (SharedEngineCommand(_create, 'A'), null, SharedEngineError.alreadyCreated),
  (SharedEngineCommand(_create, 'C'), null, SharedEngineError.unknownEngine),
  (SharedEngineCommand(_confirm, 'A', 1), 1, SharedEngineError.notDetached),
  (
    SharedEngineCommand(_detach, 'A', 7),
    7,
    SharedEngineError.unknownAttachment
  ),
  (SharedEngineCommand(_detach, 'A', 1), 1, null),
  (SharedEngineCommand(_detach, 'B', 1), 1, null),
  (SharedEngineCommand(_create, 'A'), 2, null),
  (SharedEngineCommand(_detach, 'A', 1), 1, SharedEngineError.alreadyDetached),
  (SharedEngineCommand(_confirm, 'A', 1), 1, null),
  (
    SharedEngineCommand(_confirm, 'A', 1),
    1,
    SharedEngineError.unknownAttachment
  ),
  (SharedEngineCommand(_detach, 'A', 2), 2, null),
  (SharedEngineCommand(_confirm, 'B', 1), 1, null),
  (SharedEngineCommand(_confirm, 'A', 2), 2, null),
];

void main(List<String> args) {
  if (args.length == 1 && args.first == 'commands') {
    stdout.write(jsonEncode([for (final c in _cases) c.$1.toJson()]));
    return;
  }
  if (args.length != 2 || args.first != 'verify') {
    throw ArgumentError('Use commands or verify <Swift replies.json>');
  }
  final rows = jsonDecode(File(args[1]).readAsStringSync()) as List;
  if (rows.length != _cases.length) throw StateError('Unexpected reply count');
  for (var i = 0; i < rows.length; i++) {
    final (command, attachment, error) = _cases[i];
    final reply = SharedEngineReply.fromJson(rows[i] as Map<String, dynamic>);
    if (reply.operation != command.operation ||
        reply.engine != command.engine ||
        reply.attachment != attachment ||
        reply.error != error) {
      throw StateError('Unexpected reply for ${command.toJson()}: ${rows[i]}');
    }
  }
  print('Dart verified all ${rows.length} Swift replies.');
}
