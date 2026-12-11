##########################################################################
#
# pgAdmin 4 - PostgreSQL Tools
#
# Copyright (C) 2013 - 2026, The pgAdmin Development Team
# This software is released under the PostgreSQL Licence
#
##########################################################################

"""The Query Tool and View/Edit Data reserve their connection ids from the
server manager, so a new tool never reuses an id that is already in use,
and release what they reserved when the open fails."""

import unittest
from unittest.mock import MagicMock, patch

from pgadmin.utils.exception import ConnectionLost
from pgadmin.utils.route import BaseTestGenerator

import pgadmin.tools.sqleditor as sqleditor
from pgadmin.tools.sqleditor.utils.start_running_query import \
    StartRunningQuery

CONNECTED = (True, None, False, 'alice', None, None)
ASK_PASSWORD = (False, 'password required', True, 'alice', None, None)


def _server():
    server = MagicMock(shared=False, auth_method='password',
                       password=None, username='alice')
    server.id = 1
    server.name = 'server'
    return server


def _released(manager):
    for call in manager.release.call_args_list:
        assert list(call.kwargs) == ['conn_id'], call
        assert call.args == (), call
    return {c.kwargs['conn_id'] for c in manager.release.call_args_list}


class InitSqleditorConnIdTestCase(BaseTestGenerator):
    """_init_sqleditor() reserves the ids it picks and releases only those
    when the open fails."""

    scenarios = [
        ('New Query Tool opens', dict(
            kwargs={}, connect=[CONNECTED, CONNECTED], registry_error=False,
            reserved=2, released=set(), conn_id='101')),
        ('Upgraded Query Tool opens', dict(
            kwargs={'conn_id': '42'}, connect=[CONNECTED, CONNECTED],
            registry_error=False, reserved=1, released=set(),
            conn_id='42')),
        ('New Query Tool is asked for a password', dict(
            kwargs={}, connect=[ASK_PASSWORD], registry_error=False,
            reserved=2, released={'101', '102'}, conn_id='')),
        ('Upgraded Query Tool is asked for a password', dict(
            kwargs={'conn_id': '42'}, connect=[ASK_PASSWORD],
            registry_error=False, reserved=1, released={'101'},
            conn_id='')),
        ('Command object cannot be made', dict(
            kwargs={}, connect=[], registry_error=True, reserved=2,
            released={'101', '102'}, conn_id='')),
    ]

    def setUp(self):
        unittest.TestCase.setUp(self)

    def runTest(self):
        manager = MagicMock()
        manager.reserve_conn_id.side_effect = ['101', '102']
        manager.connection.return_value = MagicMock(sign_in_again=False)
        connect = MagicMock(side_effect=self.connect)

        with self.app.test_request_context(), \
                patch.object(sqleditor, 'get_server',
                             return_value=_server()), \
                patch.object(sqleditor, 'get_driver') as get_driver, \
                patch.object(sqleditor, 'ObjectRegistry') as registry, \
                patch.object(sqleditor, 'Preferences'), \
                patch.object(sqleditor, 'pickle'), \
                patch.object(sqleditor, '_connect', connect):
            get_driver.return_value.connection_manager.return_value = \
                manager
            if self.registry_error:
                registry.get_object.side_effect = Exception('failed')
            error, _, conn_id, _ = sqleditor._init_sqleditor(
                1, True, 1, 1, 1, **self.kwargs)

        self.assertEqual(manager.reserve_conn_id.call_count, self.reserved)
        self.assertEqual(_released(manager), self.released)
        self.assertEqual(conn_id, self.conn_id)
        self.assertEqual(error, conn_id == '')
        if not error:
            kwargs = registry.get_object.call_args.kwargs
            self.assertEqual(kwargs['conn_id'], self.conn_id)
            self.assertEqual(kwargs['conn_id_ac'], '102'
                             if self.reserved == 2 else '101')


class InitSqleditorConnectionLostTestCase(BaseTestGenerator):
    """A lost connection is raised after the ids reserved here are
    released."""

    scenarios = [
        ('New Query Tool loses its connection', dict(
            kwargs={}, released={'101', '102'})),
        ('Upgraded Query Tool loses its connection', dict(
            kwargs={'conn_id': '42'}, released={'101'})),
    ]

    def setUp(self):
        unittest.TestCase.setUp(self)

    def runTest(self):
        manager = MagicMock()
        manager.reserve_conn_id.side_effect = ['101', '102']
        manager.connection.side_effect = \
            sqleditor.ConnectionLost(1, None, None)

        with self.app.test_request_context(), \
                patch.object(sqleditor, 'get_server',
                             return_value=_server()), \
                patch.object(sqleditor, 'get_driver') as get_driver, \
                patch.object(sqleditor, 'ObjectRegistry'), \
                patch.object(sqleditor, 'Preferences'), \
                patch.object(sqleditor, 'pickle'):
            get_driver.return_value.connection_manager.return_value = \
                manager
            with self.assertRaises(sqleditor.ConnectionLost):
                sqleditor._init_sqleditor(1, True, 1, 1, 1, **self.kwargs)

        self.assertEqual(_released(manager), self.released)


class InitSqleditorNoServerTestCase(BaseTestGenerator):
    """No id is reserved when the server cannot be found."""

    scenarios = [
        ('Server not found', dict()),
    ]

    def setUp(self):
        unittest.TestCase.setUp(self)

    def runTest(self):
        manager = MagicMock()

        with self.app.test_request_context(), \
                patch.object(sqleditor, 'get_server', return_value=None), \
                patch.object(sqleditor, 'get_driver') as get_driver:
            get_driver.return_value.connection_manager.return_value = \
                manager
            error, _, _, _ = sqleditor._init_sqleditor(1, True, 1, 1, 1)

        self.assertTrue(error)
        manager.reserve_conn_id.assert_not_called()


class InitViewdataConnIdTestCase(BaseTestGenerator):
    """View/Edit Data reserves its id and releases it when the open fails,
    as no session is stored for anything to close it later."""

    scenarios = [
        ('View/Edit Data is asked for a password', dict(
            connect=ASK_PASSWORD, registry_error=None, status=428)),
        ('Object is gone', dict(
            connect=CONNECTED, registry_error=sqleditor.ObjectGone('gone'),
            status=410)),
        ('View/Edit Data loses its connection', dict(
            connect=CONNECTED, registry_error=None, status=503,
            conn_error=sqleditor.ConnectionLost(1, None, None))),
        ('SSH tunnel lost connecting the default connection', dict(
            connect=CONNECTED, registry_error=None, status=503,
            default_connect_error=sqleditor.SSHTunnelConnectionLost('t'))),
        ('SSH tunnel lost connecting the tab\'s connection', dict(
            connect=CONNECTED, registry_error=None, status=503,
            connect_error=sqleditor.SSHTunnelConnectionLost('t'))),
    ]
    conn_error = None
    connect_error = None
    default_connect_error = None

    def setUp(self):
        unittest.TestCase.setUp(self)

    def runTest(self):
        manager = MagicMock()
        manager.reserve_conn_id.side_effect = ['201']
        conn = MagicMock(sign_in_again=False)
        conn.connect.return_value = (True, None)
        conn.connect.side_effect = self.connect_error
        default_conn = MagicMock(sign_in_again=False)
        default_conn.connect.return_value = (True, None)
        default_conn.connect.side_effect = self.default_connect_error

        def connection(**kwargs):
            if self.conn_error:
                raise self.conn_error
            return conn if 'conn_id' in kwargs else default_conn
        manager.connection.side_effect = connection

        with patch.object(sqleditor, 'get_server', return_value=_server()), \
                patch.object(sqleditor, 'get_driver') as get_driver, \
                patch.object(sqleditor, 'ObjectRegistry') as registry, \
                patch.object(sqleditor, '_connect',
                             return_value=self.connect):
            get_driver.return_value.connection_manager.return_value = \
                manager
            registry.get_object.side_effect = self.registry_error
            response = self.tester.post(
                '/sqleditor/initialize/viewdata/1/3/table/2/3/4/5')

        self.assertEqual(response.status_code, self.status)
        self.assertEqual(manager.reserve_conn_id.call_count, 1)
        lookups = [c.kwargs for c in manager.connection.call_args_list]
        self.assertEqual(
            (lookups[0]['conn_id'], lookups[0]['did']), ('201', 4))
        if len(lookups) > 1:
            self.assertEqual(lookups[1:], [{'did': 4}])
        if self.default_connect_error:
            conn.connect.assert_not_called()
        if self.connect_error:
            default_conn.connect.assert_called_once()
            conn.connect.assert_called_once()
        self.assertEqual(_released(manager), {'201'})


class StartRunningQueryConnIdTestCase(BaseTestGenerator):
    """Running a query on a transaction with no connection reserves a new
    id, released when the query cannot start; one with a connection keeps
    its id."""

    scenarios = [
        ('Transaction has no connection',
         dict(conn_id=None, error=None, release_raises=False)),
        ('Transaction has a connection',
         dict(conn_id='9', error=None, release_raises=False)),
        ('Connection lost', dict(conn_id=None, error=ConnectionLost,
                                 release_raises=False)),
        ('Release fails', dict(conn_id=None, error=ConnectionLost,
                               release_raises=True)),
        ('Query starts', dict(conn_id=None, error=None, release_raises=False,
                              starts=True)),
    ]
    starts = False

    def setUp(self):
        unittest.TestCase.setUp(self)

    def runTest(self):
        trans_obj = MagicMock(conn_id=self.conn_id)
        manager = MagicMock()
        if not self.starts:
            manager.connection.side_effect = (
                ConnectionLost(1, 'postgres', '0') if self.error
                else Exception('stop here'))
        if self.release_raises:
            manager.release.side_effect = Exception('release failed')
        logger = MagicMock()

        module = 'pgadmin.tools.sqleditor.utils.start_running_query'
        with self.app.test_request_context(), \
                patch(module + '.StartRunningQuery'
                      '.retrieve_session_information',
                      return_value={'command_obj': b''}), \
                patch(module + '.pickle.loads', return_value=trans_obj), \
                patch(module + '.get_driver') as get_driver, \
                patch(module + '.apply_explain_plan_wrapper_if_needed'), \
                patch(module + '.get_display_bytea_as_hex'), \
                patch(module + '.QueryThread'), \
                patch(module + '.make_json_response'), \
                patch(module + '.StartRunningQuery'
                      '.save_transaction_in_session'):
            get_driver.return_value.connection_manager.return_value = \
                manager
            run = StartRunningQuery(MagicMock(), logger).execute
            if self.error:
                self.assertRaises(self.error, run, 'SELECT 1', 1234, {})
            else:
                run('SELECT 1', 1234, {})

        used = manager.connection.call_args.kwargs['conn_id']
        if self.starts:
            trans_obj.set_connection_id.assert_called_once_with(used)
            manager.release.assert_not_called()
        elif self.conn_id is None:
            manager.reserve_conn_id.assert_called_once_with()
            self.assertIs(used, manager.reserve_conn_id.return_value)
            manager.release.assert_called_once_with(conn_id=used)
        else:
            manager.reserve_conn_id.assert_not_called()
            self.assertEqual(used, '9')
            manager.release.assert_not_called()
        self.assertEqual(logger.exception.called, self.release_raises)
