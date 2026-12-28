"""Read-only graph observer. Usage: graph.py MODE ARGS

watch NODE SECONDS        time when NODE leaves the graph (epoch seconds)
fresh NODE WAIT           start new, wait, report whether NODE is listed, and time a get_parameters call
qos TOPIC WAIT            endpoint QoS on TOPIC and qos_check_compatible for each pair
settle NODES SECONDS      time from start until NODES nodes, all named, are visible
rosout WAIT               /rosout entries that a transient-local joiner receives
"""
import json, sys, time
T0 = time.time()
import rclpy
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_check_compatible

mode, args = sys.argv[1], sys.argv[2:]
rclpy.init()
n = rclpy.create_node('observer', enable_rosout=False, start_parameter_services=False)
T1 = time.time()
names = lambda: [x for x in n.get_node_names() if x != 'observer']


def spin(s):
    end = time.time() + s
    while time.time() < end:
        rclpy.spin_once(n, timeout_sec=0.02)


if mode == 'watch':
    seen, end = False, time.time() + float(args[1])
    while time.time() < end:
        here = args[0] in names()
        if here and not seen:
            print('SEEN %.2f' % time.time(), flush=True)
            seen = True
        if seen and not here:
            print('GONE %.2f' % time.time(), flush=True)
            break
        time.sleep(0.05)
    else:
        print('STILL %.2f' % time.time() if seen else 'NEVER', flush=True)
elif mode == 'fresh':
    spin(float(args[1]))
    print('listed', args[0] in names(), 'all', names())
    from rcl_interfaces.srv import ListParameters
    c = n.create_client(ListParameters, f'/{args[0]}/list_parameters')
    ready = c.wait_for_service(timeout_sec=2)
    t, f = time.time(), c.call_async(ListParameters.Request())
    rclpy.spin_until_future_complete(n, f, timeout_sec=2)
    print('service ready', ready, 'answered', f.done(), 'after %.3f s' % (time.time() - t))
    if f.done():
        print('parameters', [p for p in f.result().result.names if 'qos' in p])
elif mode == 'qos':
    spin(float(args[1]))
    fmt = lambda e: (e.node_name, e.topic_type, e.qos_profile.reliability.name, e.qos_profile.durability.name,
                     e.qos_profile.history.name, e.qos_profile.depth)
    P, S = n.get_publishers_info_by_topic(args[0]), n.get_subscriptions_info_by_topic(args[0])
    for p in P:
        print('pub', *fmt(p))
    for s in S:
        print('sub', *fmt(s))
        for p in P:
            r, why = qos_check_compatible(p.qos_profile, s.qos_profile)
            print('  check', p.node_name, '->', s.node_name, r.name, why)
elif mode == 'settle':
    want, peak = int(args[0]), 0
    while time.time() - T1 < float(args[1]):
        ns = names()
        eps = [e for t, _ in n.get_topic_names_and_types() for e in n.get_publishers_info_by_topic(t)]
        unknown = sum(e.node_name.startswith('_NODE') for e in eps)
        peak = max(peak, unknown)
        # each test node publishes its own topic, /rosout and /parameter_events
        if len(ns) >= want and not unknown and len(eps) >= 3 * want:
            print('settled after %.2f s from node creation, %.2f s from process start; peak unknown endpoints %d'
                  % (time.time() - T1, time.time() - T0, peak))
            break
        time.sleep(0.02)
    else:
        print('NOT settled', len(ns), unknown, len(eps))
elif mode == 'rosout':
    from rcl_interfaces.msg import Log
    n.create_subscription(Log, '/rosout', lambda m: print('LOG', m.name, repr(m.msg), m.file, m.function, m.line, flush=True),
                          QoSProfile(depth=1000, reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.TRANSIENT_LOCAL))
    spin(float(args[0]))
    print('end')
