##########################################################################
#
# pgAdmin 4 - PostgreSQL Tools
#
# Copyright (C) 2013 - 2026, The pgAdmin Development Team
# This software is released under the PostgreSQL Licence
#
##########################################################################

"""Closing a Query Tool tab releases its connections by id, and never
creates an entry in the server manager to do so."""

import contextlib
import pickle
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

from flask import session

from pgadmin.utils.route import BaseTestGenerator

import pgadmin.tools.sqleditor as sqleditor


class CloseSqleditorSessionTestCase(BaseTestGenerator):

    scenarios = [
        ('Main connected, autocomplete never opened',
         dict(main='live', autocomplete=None, cancelled=['11'], adhoc=True)),
        ('Main dead, autocomplete never opened',
         dict(main='dead', autocomplete=None, cancelled=[], adhoc=False)),
        ('Both connected',
         dict(main='live', autocomplete='live', cancelled=['11', '12'],
              adhoc=True)),
        ('Cancel raises',
         dict(main='raises', autocomplete=None, cancelled=['11'], adhoc=True)),
        ('No entries at all',
         dict(main=None, autocomplete=None, cancelled=[], adhoc=False)),
    ]

    def setUp(self):
        unittest.TestCase.setUp(self)

    @staticmethod
    def _conn(kind):
        conn = MagicMock()
        conn.connected.return_value = kind != 'dead'
        if kind == 'raises':
            conn.cancel_transaction.side_effect = Exception('gone')
        return conn

    def runTest(self):
        connections = {}
        conns = {}
        for conn_id, kind in (('11', self.main), ('12', self.autocomplete)):
            if kind is not None:
                conns[conn_id] = self._conn(kind)
                connections['CONN:' + conn_id] = conns[conn_id]

        manager = MagicMock()
        manager.connections = connections
        manager.connection.side_effect = AssertionError('must not create')
        adhoc = MagicMock()
        parent = MagicMock()
        parent.attach_mock(manager.release, 'release')
        parent.attach_mock(adhoc, 'adhoc')
        cmd_obj = SimpleNamespace(conn_id='11', conn_id_ac='12', sid=1,
                                  did=5)

        with self.app.test_request_context(), \
                patch.object(sqleditor, 'get_driver') as get_driver, \
                patch.object(sqleditor, 'check_and_delete_adhoc_server',
                             adhoc):
            get_driver.return_value.connection_manager.return_value = \
                manager
            session['gridData'] = {
                '7': {'command_obj': pickle.dumps(cmd_obj)}}
            with (self.assertLogs(self.app.logger, 'ERROR')
                  if self.main == 'raises' else contextlib.nullcontext()):
                sqleditor.close_sqleditor_session(7)

        # The adhoc check counts live connections only, so it runs only when
        # this tab's own was live.
        expected = [call.release(conn_id='11'), call.release(conn_id='12')]
        if self.adhoc:
            expected.append(call.adhoc(1))
        self.assertEqual(parent.mock_calls, expected)
        for conn_id, conn in conns.items():
            if conn_id in self.cancelled:
                conn.cancel_transaction.assert_called_once_with(conn_id, 5)
            else:
                conn.cancel_transaction.assert_not_called()
