from setuptools import setup

setup(
    name='demo_perception',
    version='0.1.0',
    packages=['demo_perception'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/demo_perception']),
        ('share/demo_perception', ['package.xml']),
    ],
    install_requires=['setuptools'],
    entry_points={
        'console_scripts': [
            'object_detector = demo_perception.object_detector:main',
        ],
    },
)
