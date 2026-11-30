from setuptools import find_packages, setup

setup(
    name='shm_transport_cli', version='0.1.0',
    packages=find_packages(exclude=['test']),
    data_files=[('share/ament_index/resource_index/packages', ['resource/shm_transport_cli']),
                ('share/shm_transport_cli', ['package.xml', 'README.md'])],
    install_requires=['setuptools'], extras_require={'test': ['pytest']},
    zip_safe=True, maintainer='Maik Knof', maintainer_email='maik.knof@gmx.de',
    description='Shared-memory topic inspection and diagnostics.', license='Apache-2.0',
    entry_points={'ros2cli.command': ['shm_topic = shm_transport_cli.command:ShmTopicCommand']},
)
