import errno
import socket
import unittest

from integracao.mysql_unimed import mysql_error


class MySQLErrors(unittest.TestCase):
    def test_network_errors_are_distinct_and_keep_private_message_out(self):
        for cause, text in [(socket.gaierror(-2,'private'),'DNS'),(ConnectionRefusedError(errno.ECONNREFUSED,'private'),'recusada'),
                            (TimeoutError('private'),'Tempo esgotado'),(OSError(errno.ENETUNREACH,'private'),'rota')]:
            with self.subTest(cause=cause):
                exc=Exception(2003,'private')
                exc.original_exception=cause
                result=mysql_error(exc,'conexão','192.0.2.1')
                self.assertIn(text,result)
                self.assertIn('MySQL 2003',result)
                self.assertNotIn('private',result)
                self.assertNotIn('próprio contêiner',result)
        self.assertIn('próprio contêiner',mysql_error(exc,'conexão','127.0.0.1'))

    def test_permission_schema_and_login_errors(self):
        for code,hint in [(1049,'BANCO_DATABASE'),(1142,'SELECT'),(1146,'receipts'),(1054,'coluna'),(9999,'9999')]:
            detail=mysql_error(Exception(code,'private'),'consulta a receipts','mysql')
            self.assertIn(hint,detail)
            self.assertIn('consulta a receipts',detail)
            self.assertNotIn('private',detail)
        for code,msg in [(1130,"Host '192.0.2.2' is not allowed"),(1045,"Access denied for user 'private'@'192.0.2.2'")]:
            detail=mysql_error(Exception(code,msg),'conexão','mysql')
            self.assertIn('192.0.2.2',detail)
            self.assertNotIn('private',detail)
