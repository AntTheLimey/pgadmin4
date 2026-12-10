##########################################################################
#
# pgAdmin 4 - PostgreSQL Tools
#
# Copyright (C) 2013 - 2026, The pgAdmin Development Team
# This software is released under the PostgreSQL Licence
#
##########################################################################

"""An adhoc server is kept while an open tab still holds a reserved
connection id on it, and deleted once the last one is released."""

import pickle
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from flask import session

import pgadmin.misc.workspaces as workspaces
import pgadmin.tools.sqleditor as sqleditor
from pgadmin.utils.driver.psycopg3.server_manager import ServerManager
from pgadmin.utils.route import BaseTestGenerator


class AdhocServerKeptWhileIdsReservedTest(BaseTestGenerator):

    scenarios = [('Change of connection on an adhoc server', dict())]

    def runTest(self):
        m = ServerManager.__new__(ServerManager)
        m.connections = {}
        m.db_info = {}
        m.db = 'postgres'
        # The old tab's ids, then the new tab's, reserved before the old
        # tab is closed; the new tab's connection is not opened yet.
        m.reserved_conn_ids.update({'11', '12', '21', '22'})
        driver = MagicMock()
        driver.connection_manager.return_value = m

        with patch.object(workspaces, 'get_server',
                          return_value=SimpleNamespace(is_adhoc=True)), \
                patch.object(workspaces, 'get_open_psql_connections',
                             return_value={}), \
                patch.object(workspaces, 'get_driver',
                             return_value=driver), \
                patch.object(workspaces, 'delete_adhoc_servers') as delete, \
                patch.object(m, 'stop_ssh_tunnel'), \
                patch.object(m, 'update_session'):
            for conn_id in ('11', '12'):
                m.release(conn_id=conn_id)
            workspaces.check_and_delete_adhoc_server(1)
            delete.assert_not_called()

            for conn_id in ('21', '22'):
                m.release(conn_id=conn_id)
            workspaces.check_and_delete_adhoc_server(1)
            delete.assert_called_once_with(1)


class AdhocServerDeletedWithLastTabTest(BaseTestGenerator):
    """Closing a tab keeps the server while another tab, not connected,
    is open, and closing that last tab deletes it."""

    scenarios = [('Last tab closed is not connected', dict())]

    def runTest(self):
        m = ServerManager.__new__(ServerManager)
        m.connections = {'CONN:11': MagicMock()}
        m.db_info = {}
        m.db = 'postgres'
        m.reserved_conn_ids.update({'11', '12', '21', '22'})
        driver = MagicMock()
        driver.connection_manager.return_value = m
        grid = {
            tid: {'command_obj': pickle.dumps(SimpleNamespace(
                conn_id=ids[0], conn_id_ac=ids[1], sid=1, did=5))}
            for tid, ids in (('7', ('11', '12')), ('8', ('21', '22')))}

        with self.app.test_request_context(), \
                patch.object(sqleditor, 'get_driver', return_value=driver), \
                patch.object(workspaces, 'get_driver', return_value=driver), \
                patch.object(workspaces, 'get_server',
                             return_value=SimpleNamespace(is_adhoc=True)), \
                patch.object(workspaces, 'get_open_psql_connections',
                             return_value={}), \
                patch.object(workspaces, 'delete_adhoc_servers') as delete, \
                patch.object(m, 'stop_ssh_tunnel'), \
                patch.object(m, 'update_session'):
            session['gridData'] = grid
            sqleditor.close_sqleditor_session(7)
            delete.assert_not_called()
            sqleditor.close_sqleditor_session(8)
            delete.assert_called_once_with(1)
