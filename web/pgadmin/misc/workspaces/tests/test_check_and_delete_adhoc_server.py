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

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pgadmin.misc.workspaces as workspaces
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
