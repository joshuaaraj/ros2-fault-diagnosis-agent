"""Start the demo pipeline, one process per node.

Each node has a `<node>_args` option holding ordinary ROS arguments for that node,
such as `-p name:=value` or `-r from:=to`.
"""
import shlex

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

NODES = [
    ('demo_pipeline', 'camera_driver'),
    ('demo_perception', 'object_detector'),
]


def start_node(context, package, executable):
    arguments = LaunchConfiguration(f'{executable}_args').perform(context)
    return [Node(
        package=package,
        executable=executable,
        ros_arguments=shlex.split(arguments),
        output='screen',
    )]


def generate_launch_description():
    actions = []
    for package, executable in NODES:
        actions.append(DeclareLaunchArgument(
            f'{executable}_args',
            default_value='',
            description=f'Extra ROS arguments for /{executable}'))
        actions.append(OpaqueFunction(function=start_node, args=[package, executable]))
    return LaunchDescription(actions)
