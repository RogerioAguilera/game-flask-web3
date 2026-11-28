"""Read and update the game tree stored in Neo4j."""

import os

from neo4j import GraphDatabase


class BranchChanged(ValueError):
    """The current tree no longer matches the branch played by the user."""


class Neo4jTree:
    def __init__(self):
        self.database = os.getenv('NEO4J_DATABASE', 'neo4j')
        self.driver = GraphDatabase.driver(
            os.getenv('NEO4J_URI', 'neo4j://localhost:7687'),
            auth=(os.getenv('NEO4J_USERNAME', 'neo4j'), os.environ['NEO4J_PASSWORD']),
        )

    @staticmethod
    def _read(tx):
        records = tx.run("""
            MATCH (n:GameFlaskNode)
            OPTIONAL MATCH (n)-[r:RESPOSTA]->(target:GameFlaskNode)
            RETURN properties(n) AS node, n:Pergunta AS question,
                   collect(CASE WHEN r IS NOT NULL THEN [r.valor, target.id] END) AS branches
            ORDER BY node.id
        """)
        questions, guesses = {}, {}
        for record in records:
            node = record['node']
            if record['question']:
                branches = record['branches']
                if len(branches) != 2 or {answer for answer, _ in branches} != {'yes', 'no'}:
                    raise ValueError(f"Ramos inválidos na pergunta {node['id']}.")
                node.update(branches)
                questions[node['id']] = node
            else:
                guesses[node['id']] = node
        if 1 not in questions:
            raise ValueError('Importe o grafo inicial antes de iniciar o jogo.')
        return questions, guesses

    def read(self):
        with self.driver.session(database=self.database) as session:
            return session.execute_read(self._read)

    def learn(self, parent_id, direction, wrong_id, edit_tree):
        with self.driver.session(database=self.database) as session:
            return session.execute_write(
                self._learn, parent_id, direction, wrong_id, edit_tree,
            )

    @classmethod
    def _learn(cls, tx, parent_id, direction, wrong_id, edit_tree):
        # Hold a write lock on the root until commit, serializing the branch
        # check, deduplication and allocation of IDs across Flask workers.
        tx.run("""
            MATCH (root:GameFlaskNode:Pergunta {id: 1})
            SET root._learn_lock = true
            REMOVE root._learn_lock
        """).consume()
        questions, guesses = cls._read(tx)
        question_ids, guess_ids = set(questions), set(guesses)
        target_id, character = edit_tree(questions, guesses)
        if target_id == wrong_id:
            return character

        if target_id not in question_ids:
            question = questions[target_id]
            for guess_id in guesses.keys() - guess_ids:
                tx.run("""
                    CREATE (g:GameFlaskNode:Palpite)
                    SET g = $props
                """, props=guesses[guess_id]).consume()
            props = {key: value for key, value in question.items() if key not in ('yes', 'no')}
            tx.run("""
                MATCH (yes:GameFlaskNode {id: $yes}), (no:GameFlaskNode {id: $no})
                CREATE (q:GameFlaskNode:Pergunta)
                SET q = $props
                CREATE (q)-[:RESPOSTA {valor: 'yes'}]->(yes),
                       (q)-[:RESPOSTA {valor: 'no'}]->(no)
            """, props=props, yes=question['yes'], no=question['no']).consume()

        record = tx.run("""
            MATCH (parent:GameFlaskNode:Pergunta {id: $parent_id})
                  -[branch:RESPOSTA {valor: $direction}]->
                  (:GameFlaskNode:Palpite {id: $wrong_id})
            MATCH (target:GameFlaskNode:Pergunta {id: $target_id})
            DELETE branch
            CREATE (parent)-[:RESPOSTA {valor: $direction}]->(target)
            RETURN count(*) AS updated
        """, parent_id=parent_id, direction=direction, wrong_id=wrong_id,
            target_id=target_id).single()
        if record['updated'] != 1:
            raise BranchChanged()
        return character
