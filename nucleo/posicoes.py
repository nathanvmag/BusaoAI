"""De onde vêm os registros de GPS na hora de prever.

Duas fontes com a mesma interface, `disponiveis(veiculo, em)`:

  GpsEmMemoria   tudo carregado de arquivos brutos (geração dos CSVs, validação)
  Posicoes       tabela Parquet consultada sob demanda (serviço no ar)

As duas aplicam a mesma regra de corte, então a previsão sai igual por
qualquer uma delas.
"""
import csv
import tempfile
from collections import defaultdict
from pathlib import Path

import duckdb

from . import gps as _gps
from .gps import Registro

JANELA_S = 900.0
COLUNAS = "id_veiculo, t, lat, lon, shape_id, servico, recebido"


class GpsEmMemoria:
    def __init__(self, por_veiculo: dict):
        self.por_veiculo = por_veiculo

    def disponiveis(self, veiculo: str, em: float, janela_s: float = JANELA_S):
        return _gps.disponiveis(self.por_veiculo.get(veiculo, []), em, janela_s)

    def veiculos(self):
        return set(self.por_veiculo)

    def da_linha(self, servico: str, em: float, janela_s: float = 3600.0) -> dict:
        """Registros de uma linha que existiam em `em`, por veículo, dentro da janela."""
        saida = {}
        for veiculo, registros in self.por_veiculo.items():
            vistos = [r for r in _gps.disponiveis(registros, em, janela_s) if r.servico == servico]
            if vistos:
                saida[veiculo] = vistos
        return saida


def gravar_posicoes(por_veiculo: dict, caminho) -> int:
    """Grava os registros limpos em Parquet, ordenados por veículo e horário. Devolve quantos gravou."""
    total = 0
    with tempfile.TemporaryDirectory() as pasta:
        provisorio = Path(pasta) / "posicoes.csv"
        with open(provisorio, "w", newline="", encoding="utf-8") as arquivo:
            escritor = csv.writer(arquivo)
            escritor.writerow(["id_veiculo", "t", "lat", "lon", "shape_id", "servico", "recebido"])
            for veiculo, registros in por_veiculo.items():
                for r in registros:
                    # repr() preserva o número exato: a API tem de ver o mesmo valor que gerou o CSV.
                    escritor.writerow([veiculo, repr(r.t), repr(r.lat), repr(r.lon), r.shape_id, r.servico, repr(r.recebido)])
                    total += 1
        con = duckdb.connect()
        origem, destino = str(provisorio).replace("'", "''"), str(caminho).replace("'", "''")
        con.execute(
            "copy (select * from read_csv('" + origem + "', header = true, columns = {"
            "'id_veiculo': 'varchar', 't': 'double', 'lat': 'double', 'lon': 'double', "
            "'shape_id': 'varchar', 'servico': 'varchar', 'recebido': 'double'}) "
            "order by id_veiculo, t, recebido) to '" + destino + "' "
            "(format parquet, compression zstd, row_group_size 50000)"
        )
        con.close()
    return total


class Posicoes:
    """Registros de GPS limpos, lidos de um Parquet gerado por preparo.replay."""

    def __init__(self, caminho):
        self.caminho = str(caminho)
        self._con = duckdb.connect()
        self._con.execute(f"create view posicoes as select * from read_parquet('{self.caminho.replace(chr(39), chr(39) * 2)}')")

    def _cursor(self):
        # Um cursor por consulta: o serviço atende requisições em paralelo.
        return self._con.cursor()

    def disponiveis(self, veiculo: str, em: float, janela_s: float = JANELA_S):
        linhas = self._cursor().execute(
            "select t, lat, lon, coalesce(shape_id, ''), coalesce(servico, ''), recebido from posicoes "
            "where id_veiculo = ? and t >= ? and t < ? and recebido < ? order by t",
            [veiculo, em - janela_s, em, em],
        ).fetchall()
        return [Registro(*linha) for linha in linhas]

    def em_memoria(self, veiculos, t_min: float, t_max: float) -> GpsEmMemoria:
        """Carrega de uma vez os registros de vários veículos entre dois instantes."""
        por_veiculo = defaultdict(list)
        veiculos = sorted(set(veiculos))
        if veiculos:
            linhas = self._cursor().execute(
                "select id_veiculo, t, lat, lon, coalesce(shape_id, ''), coalesce(servico, ''), recebido from posicoes "
                "where id_veiculo in (select unnest(?)) and t >= ? and t < ? order by id_veiculo, t",
                [veiculos, t_min, t_max],
            ).fetchall()
            for veiculo, *resto in linhas:
                por_veiculo[veiculo].append(Registro(*resto))
        return GpsEmMemoria(dict(por_veiculo))

    def ultimos(self, em: float, servico: str = None, shape_ids=None, recente_s: float = 300.0):
        """Último registro disponível de cada veículo no instante `em`, filtrando por linha ou traçados."""
        filtro, parametros = "", [em - recente_s, em, em]
        if servico is not None:
            filtro += " and servico = ?"
            parametros.append(servico)
        if shape_ids is not None:
            filtro += " and shape_id in (select unnest(?))"
            parametros.append(sorted(shape_ids))
        linhas = self._cursor().execute(
            "select id_veiculo, t, lat, lon, coalesce(shape_id, ''), coalesce(servico, ''), recebido from ("
            "  select *, row_number() over (partition by id_veiculo order by t desc) as ordem from posicoes"
            f"  where t >= ? and t < ? and recebido < ?{filtro}"
            ") where ordem = 1 order by id_veiculo",
            parametros,
        ).fetchall()
        return {veiculo: Registro(*resto) for veiculo, *resto in linhas}

    def da_linha(self, servico: str, em: float, janela_s: float = 3600.0) -> dict:
        """Registros de uma linha que existiam em `em`, por veículo, dentro da janela."""
        linhas = self._cursor().execute(
            "select id_veiculo, t, lat, lon, coalesce(shape_id, ''), coalesce(servico, ''), recebido from posicoes "
            "where servico = ? and t >= ? and t < ? and recebido < ? order by id_veiculo, t",
            [servico, em - janela_s, em, em],
        ).fetchall()
        saida = defaultdict(list)
        for veiculo, *resto in linhas:
            saida[veiculo].append(Registro(*resto))
        return dict(saida)

    def linhas_ativas(self, em: float, janela_s: float = 3600.0):
        """Linhas com algum registro na janela antes de `em`."""
        return [l[0] for l in self._cursor().execute(
            "select distinct servico from posicoes where servico is not null and servico <> '' "
            "and t >= ? and t < ? and recebido < ? order by 1", [em - janela_s, em, em]).fetchall()]

    def frota_ativa(self, em: float, recente_s: float = 300.0):
        """Último registro de cada veículo com GPS nos últimos minutos antes de `em`."""
        return self.ultimos(em, recente_s=recente_s)

    def janelas(self):
        """Dias cobertos pela tabela, com o primeiro e o último registro de cada um."""
        return self._cursor().execute(
            "select strftime(to_timestamp(t) at time zone 'UTC', '%Y-%m-%d') as dia, min(t), max(t), "
            "count(*), count(distinct id_veiculo) from posicoes group by 1 order by 1"
        ).fetchall()
