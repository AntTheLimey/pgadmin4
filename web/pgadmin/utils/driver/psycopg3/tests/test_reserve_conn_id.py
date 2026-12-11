##########################################################################
#
# pgAdmin 4 - PostgreSQL Tools
#
# Copyright (C) 2013 - 2026, The pgAdmin Development Team
# This software is released under the PostgreSQL Licence
#
##########################################################################

"""Regression tests for #10989: the server manager reserves the connection
ids it hands out, so two Query Tools cannot be given the same id before
either has made its connection."""

import threading
from unittest.mock import MagicMock, patch

from pgadmin.utils.driver.psycopg3 import server_manager
from pgadmin.utils.driver.psycopg3.server_manager import ServerManager
from pgadmin.utils.route import BaseTestGenerator


def _manager():
    m = ServerManager.__new__(ServerManager)
    m.connections = {}
    m.db_info = {}
    m.db = 'postgres'
    return m


class ReserveSkipsTakenIdsTest(BaseTestGenerator):
    """An id in use or already reserved is not handed out."""

    scenarios = [('Reserve skips taken ids', dict())]

    def runTest(self):
        m = _manager()
        m.connections = {'CONN:5': MagicMock()}
        m.reserved_conn_ids.add('6')
        with patch.object(server_manager.secrets, 'choice',
                          side_effect=[5, 6, 7]):
            self.assertEqual(m.reserve_conn_id(), '7')
        self.assertIn('7', m.reserved_conn_ids)


class ManagerWithoutInitCanReserveTest(BaseTestGenerator):
    """A manager made without __init__() can reserve."""

    scenarios = [('Manager without init can reserve', dict())]

    def runTest(self):
        m = ServerManager.__new__(ServerManager)
        m.connections = {}
        self.assertIsInstance(m.reserve_conn_id(), str)


class _SlowCheckSet(set):
    """
    A set whose first membership test waits for a second one, so that
    without a lock both threads pass the check before either adds.
    """

    def __init__(self):
        super().__init__()
        self.second_check = threading.Event()
        self.calls = 0

    def __contains__(self, item):
        found = super().__contains__(item)
        self.calls += 1
        if self.calls == 1:
            self.second_check.wait(0.5)
        else:
            self.second_check.set()
        return found


class ConcurrentReserveTest(BaseTestGenerator):
    """Two threads drawing the same number get different ids."""

    scenarios = [('Concurrent reserve', dict())]

    def runTest(self):
        m = _manager()
        m.reserved_conn_ids = _SlowCheckSet()
        results = []
        with patch.object(server_manager.secrets, 'choice',
                          side_effect=[9, 9, 10]):
            threads = [threading.Thread(
                target=lambda: results.append(m.reserve_conn_id()))
                for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(sorted(results), ['10', '9'])


def _register(m):
    with patch.object(server_manager, 'Connection'), \
            patch.object(server_manager, 'get_crypt_key',
                         return_value=(True, 'k')):
        cid = m.reserve_conn_id()
        m.connection(conn_id=cid, database='postgres')
    return cid


class ConnectionKeepsReservationTest(BaseTestGenerator):
    """Making the connection leaves the id reserved."""

    scenarios = [('Connection keeps reservation', dict())]

    def runTest(self):
        m = _manager()
        cid = _register(m)
        self.assertIn('CONN:' + cid, m.connections)
        self.assertIn(cid, m.reserved_conn_ids)


class FullReleaseKeepsReservationTest(BaseTestGenerator):
    """An open tab's id is not handed out after a full release."""

    scenarios = [('Full release keeps reservation', dict())]

    def runTest(self):
        m = _manager()
        cid = _register(m)
        with patch.object(m, 'stop_ssh_tunnel'), \
                patch.object(m, 'update_session'):
            self.assertTrue(m.release())
        self.assertEqual(m.connections, {})
        with patch.object(server_manager.secrets, 'choice',
                          side_effect=[int(cid), int(cid) + 1]):
            self.assertEqual(m.reserve_conn_id(), str(int(cid) + 1))


class ReleaseClearsReservationTest(BaseTestGenerator):
    """Releasing an id drops its reservation even with no entry."""

    scenarios = [('Release clears reservation', dict())]

    def runTest(self):
        m = _manager()
        m.reserved_conn_ids.add('8')
        self.assertFalse(m.release(conn_id='8'))
        self.assertNotIn('8', m.reserved_conn_ids)
