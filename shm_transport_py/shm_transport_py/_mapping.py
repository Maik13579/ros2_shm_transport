# Copyright 2026 Maik Knof
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""POSIX shared-memory mappings and process-shared file locks."""

from contextlib import contextmanager
import fcntl
import mmap
import os
import re
import secrets

from shm_transport_py.layout import HEADER, ShmFrameInvalid, read_layout


@contextmanager
def file_lock(fd, operation):
    """Hold an advisory lock for the complete payload read or write."""
    fcntl.flock(fd, operation)
    try:
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)


def validate_prefix(prefix):
    """Validate the configurable prefix of allocation names."""
    if not isinstance(prefix, str) or not re.fullmatch(r'[A-Za-z0-9_]{1,80}', prefix):
        raise ValueError('name_prefix must contain 1 to 80 ASCII letters, digits or underscores')


def shared_memory_path(name):
    """Resolve a validated POSIX object name within /dev/shm."""
    if not isinstance(name, str) or not re.fullmatch(r'/[A-Za-z0-9_]{1,249}', name):
        raise ShmFrameInvalid('invalid shared-memory object name')
    return '/dev/shm/' + name[1:]


class MappedRegion:
    """Own one file descriptor and mapping, optionally unlinking on close."""

    def __init__(self):
        self.name = ''
        self.fd = None
        self.mapping = None
        self.layout = None
        self.owner = False

    @classmethod
    def create(cls, prefix, layout):
        """Create a unique, owner-readable/writable allocation."""
        region = cls()
        try:
            for _ in range(16):
                region.name = '/' + prefix + '_' + secrets.token_hex(16)
                try:
                    region.fd = os.open(shared_memory_path(region.name),
                                        os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_CLOEXEC,
                                        0o600)
                    break
                except FileExistsError:
                    continue
            if region.fd is None:
                raise RuntimeError('could not allocate a unique shared-memory name')
            region.owner = True
            region.layout = layout
            with file_lock(region.fd, fcntl.LOCK_EX):
                os.ftruncate(region.fd, layout.total_size)
                region.mapping = mmap.mmap(region.fd, layout.total_size, access=mmap.ACCESS_WRITE)
                region.mapping[:len(layout.pack())] = layout.pack()
            return region
        except BaseException:
            region.close()
            raise

    @classmethod
    def open(cls, name):
        """Open a read-only mapping and validate its header under a shared lock."""
        region = cls()
        region.name = name
        try:
            try:
                region.fd = os.open(shared_memory_path(name), os.O_RDONLY | os.O_CLOEXEC)
            except OSError as error:
                raise ShmFrameInvalid(
                    f'cannot open shared-memory object {name}: {error}') from error
            with file_lock(region.fd, fcntl.LOCK_SH):
                size = os.fstat(region.fd).st_size
                if size < HEADER.size:
                    raise ShmFrameInvalid('shared-memory object is smaller than its header')
                region.mapping = mmap.mmap(region.fd, size, access=mmap.ACCESS_READ)
                region.layout = read_layout(region.mapping)
            return region
        except BaseException:
            region.close()
            raise

    def close(self):
        """Release resources and unlink only allocations owned by this object."""
        name, owner = self.name, self.owner
        mapped, fd = self.mapping, self.fd
        self.name, self.owner, self.mapping, self.fd = '', False, None, None
        try:
            if owner and name:
                try:
                    os.unlink(shared_memory_path(name))
                except FileNotFoundError:
                    pass
        finally:
            if mapped is not None:
                mapped.close()
            if fd is not None:
                os.close(fd)

    def __del__(self):
        try:
            self.close()
        except OSError:
            pass
