##########################################################################
#
# pgAdmin 4 - PostgreSQL Tools
#
# Copyright (C) 2013 - 2026, The pgAdmin Development Team
# This software is released under the PostgreSQL Licence
#
##########################################################################

import json
import secrets
import time
from unittest import mock

from pgadmin.browser.server_groups.servers.databases.tests import utils as \
    database_utils
from pgadmin.tools.sqleditor.tests.execute_query_test_utils \
    import async_poll
from pgadmin.utils import server_utils
from pgadmin.utils.driver import get_driver
from pgadmin.utils.route import BaseTestGenerator
from regression.python_test_utils import test_utils
from config import PG_DEFAULT_DRIVER

CLOSE_IDS = (5550001, 5550002)
COLLISION_IDS = (5550011, 5550012)


def _manager(test):
    with test.tester.session_transaction() as sess:
        session_id = sess.sid
    with test.app.app_context():
        managers = get_driver(PG_DEFAULT_DRIVER).managers.get(session_id)
    test.assertIsNotNone(managers, 'No connection managers for the session')
    return managers[str(test.sid)]


def _reserved(manager):
    # Read this way so the tests also run against code without it.
    return set(getattr(manager, 'reserved_conn_ids', set()))


def _forced_ids(*ids):
    real_choice = secrets.choice
    forced = list(ids)

    def choice(seq):
        return forced.pop(0) if forced else real_choice(seq)

    return mock.patch('secrets.choice', side_effect=choice)


class TestQueryToolStaleConnection(BaseTestGenerator):
    """
    Closing a Query Tool must not leave a connection entry behind, and a
    new Query Tool must never be given an id that is already in use
    (issue #10989).
    """
    scenarios = [
        ('Close leaves no connection entry', dict(
            scenario='close')),
        ('Close after the backend died leaves no connection entry', dict(
            scenario='close_dead_backend')),
        ('A colliding id does not reuse a live tab connection', dict(
            scenario='collision')),
        ('A failed open leaves no connection entry', dict(
            scenario='failed_open')),
    ]

    def setUp(self):
        self.sid = self.server_information['server_id']
        server_utils.connect_server(self, self.sid)
        suffix = str(secrets.choice(range(10000, 65535)))
        self.name_a = 'stale_conn_a_' + suffix
        self.name_b = 'stale_conn_b_' + suffix
        self.addCleanup(self._drop_databases)
        self.did_a = test_utils.create_database(self.server, self.name_a)
        self.did_b = test_utils.create_database(self.server, self.name_b)
        self.connected_dids = []
        self.addCleanup(self._disconnect_databases)
        self.manager = _manager(self)

    def runTest(self):
        getattr(self, '_test_' + self.scenario)()

    def _test_close(self):
        trans_id = self._open_for_close()
        self._close(trans_id)
        self._assert_closed()

    def _test_close_dead_backend(self):
        trans_id = self._open_for_close()
        data = self._query(trans_id, 'SELECT pg_backend_pid()')
        self._terminate_backend(data['result'][0][0])
        # psycopg only marks the connection closed once it is used.
        res = self._run(trans_id, 'SELECT 1')
        self.assertEqual(res.status_code, 503, res.data)
        self.assertEqual(
            json.loads(res.data.decode())['info'], 'CONNECTION_LOST')
        self.assertFalse(
            self.manager.connections['CONN:5550001'].connected())

        self._close(trans_id)
        self._assert_closed()

    def _test_collision(self):
        self._assert_ids_free(COLLISION_IDS)
        self._connect(self.did_a)
        self._connect(self.did_b)
        trans_1, conn_id_1 = self._open(
            self.did_a, self.name_a, COLLISION_IDS)
        self.assertEqual(conn_id_1, '5550011')
        trans_2, conn_id_2 = self._open(
            self.did_b, self.name_b, COLLISION_IDS)

        self.assertEqual(self._current_database(trans_2), self.name_b)
        self.assertEqual(self._current_database(trans_1), self.name_a)
        self.assertNotIn(conn_id_2, {str(i) for i in COLLISION_IDS})

    def _test_failed_open(self):
        conns_before = set(self.manager.connections)
        reserved_before = _reserved(self.manager)
        dbname = 'no_such_db_' + str(secrets.choice(range(10000, 65535)))
        trans_id = str(secrets.choice(range(1, 9999999)))
        res = self._initialize(trans_id, self.did_b, dbname)
        # The connect error is returned as a password prompt.
        self.assertEqual(res.status_code, 428, res.data)
        self.assertIn('database "{0}" does not exist'.format(dbname),
                      json.loads(res.data.decode())['result']['errmsg'])
        self.assertEqual(set(self.manager.connections), conns_before)
        self.assertEqual(_reserved(self.manager), reserved_before)

    def _assert_ids_free(self, ids):
        for conn_id in ids:
            self.assertFalse(
                'CONN:{0}'.format(conn_id) in self.manager.connections or
                str(conn_id) in _reserved(self.manager),
                'Forced connection id {0} is already in use'.format(conn_id))
        # Leftovers would break the next scenario's precondition instead of
        # failing on the bug.
        self.addCleanup(self._release_ids, ids)

    def _open_for_close(self):
        self._assert_ids_free(CLOSE_IDS)
        self._connect(self.did_a)
        trans_id, conn_id = self._open(self.did_a, self.name_a, CLOSE_IDS)
        self.assertEqual(conn_id, '5550001')
        self.assertIn('CONN:5550001', self.manager.connections)
        self.assertNotIn('CONN:5550002', self.manager.connections)
        return trans_id

    def _assert_closed(self):
        conns = {'CONN:{0}'.format(i) for i in CLOSE_IDS}
        self.assertFalse(conns & set(self.manager.connections))
        self.assertFalse(
            {str(i) for i in CLOSE_IDS} & _reserved(self.manager))
        self.assertIn(self.did_a, self.manager.db_info)

    def _initialize(self, trans_id, did, dbname):
        return self.tester.post(
            '/sqleditor/initialize/sqleditor/{0}/{1}/{2}/{3}'.format(
                trans_id, test_utils.SERVER_GROUP, self.sid, did),
            data=json.dumps({'dbname': dbname}))

    def _open(self, did, dbname, ids):
        trans_id = str(secrets.choice(range(1, 9999999)))
        with _forced_ids(*ids):
            res = self._initialize(trans_id, did, dbname)
        self.addCleanup(self._close, trans_id)
        self.assertEqual(res.status_code, 200, res.data)
        return trans_id, json.loads(res.data.decode())['data']['connId']

    def _close(self, trans_id):
        self.tester.delete('/sqleditor/close/{0}'.format(trans_id))

    def _run(self, trans_id, sql):
        res = self.tester.post(
            '/sqleditor/query_tool/start/{0}'.format(trans_id),
            data=json.dumps({'sql': sql}), content_type='html/json')
        self.assertEqual(res.status_code, 200, res.data)
        return async_poll(tester=self.tester,
                          poll_url='/sqleditor/poll/{0}'.format(trans_id))

    def _query(self, trans_id, sql):
        res = self._run(trans_id, sql)
        self.assertEqual(res.status_code, 200, res.data)
        return json.loads(res.data.decode())['data']

    def _current_database(self, trans_id):
        data = self._query(trans_id, 'SELECT current_database()')
        self.assertTrue(data['status'], data)
        return data['result'][0][0]

    def _connect(self, did):
        database_utils.connect_database(
            self, test_utils.SERVER_GROUP, self.sid, did)
        self.connected_dids.append(did)

    def _release_ids(self, ids):
        with self.app.test_request_context():
            for conn_id in ids:
                self.manager.release(conn_id=str(conn_id))

    def _disconnect_databases(self):
        for did in self.connected_dids:
            database_utils.disconnect_database(self, self.sid, did)

    def _admin_connection(self):
        return test_utils.get_db_connection(
            self.server['db'], self.server['username'],
            self.server['db_password'], self.server['host'],
            self.server['port'], self.server['sslmode'])

    def _terminate_backend(self, pid):
        admin = self._admin_connection()
        admin.autocommit = True
        try:
            cursor = admin.cursor()
            cursor.execute('SELECT pg_terminate_backend(%s)', (pid,))
            # The terminate only signals the backend; wait for it to exit.
            deadline = time.monotonic() + 30
            while True:
                cursor.execute(
                    'SELECT 1 FROM pg_catalog.pg_stat_activity '
                    'WHERE pid = %s', (pid,))
                if cursor.fetchone() is None:
                    return
                if time.monotonic() > deadline:
                    self.fail('Backend {0} did not exit'.format(pid))
                time.sleep(0.1)
        finally:
            admin.close()

    def _drop_databases(self):
        for name in (self.name_a, self.name_b):
            connection = self._admin_connection()
            try:
                test_utils.drop_database(connection, name)
            finally:
                connection.close()
