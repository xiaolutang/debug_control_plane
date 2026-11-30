"""Test-only real hub peer controlled by Dart integration smoke."""
import asyncio
import json
import sys

from debug_control_plane.hub.server import HubServer


async def main():
    hub = HubServer(ping_interval=1, pong_timeout=5)
    subscriptions = {}
    owner = object()
    async with await hub.start('127.0.0.1', 0) as server:
        print(json.dumps({'port': server.sockets[0].getsockname()[1]}), flush=True)
        while line := await asyncio.to_thread(sys.stdin.readline):
            command = json.loads(line)
            try:
                if command['op'] == 'list':
                    result = {k: {'generation': v.generation, 'online': v.online, 'deviceId': v.identity[0], 'appId': v.identity[1]} for k, v in hub.registry.entries.items()}
                elif command['op'] == 'snapshot':
                    result = await hub.request(command['instance'], {'type': 'snapshot'})
                elif command['op'] == 'request':
                    result = await hub.request(command['instance'], {'type': 'request', 'method': command.get('method', 'GET'), 'segments': command.get('segments', ['state']), 'headers': command.get('headers', {}), 'body': command.get('body')})
                elif command['op'] == 'subscribe_start':
                    task = asyncio.create_task(hub.subscribe(command['instance'], command.get('types', []), session=owner, window=command.get('window', 1), max_events=command.get('max_events', 16)))
                    subscriptions[command['id']] = task
                    result = True
                elif command['op'] == 'subscribe_state':
                    task = subscriptions[command['id']]
                    states = list(hub.subscriptions.values())
                    result = {'done': task.done(), 'active': len(states), 'ack': any(state['ack'].is_set() for state in states)}
                    if task.done():
                        try: result['events'] = task.result()
                        except Exception as error: result['error'] = getattr(error, 'code', str(error))
                elif command['op'] == 'disconnect':
                    await hub.registry.live(command['instance']).connection.close()
                    result = True
                else:
                    raise ValueError('unknown command')
                print(json.dumps({'result': result}), flush=True)
            except Exception as error:
                print(json.dumps({'error': str(error)}), flush=True)


if __name__ == '__main__':
    asyncio.run(main())
