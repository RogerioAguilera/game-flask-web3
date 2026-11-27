"""Import the GameFlask decision graph from a JSON snapshot."""

import argparse
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from neo4j import GraphDatabase


ROOT = Path(__file__).resolve().parents[1]


def read_graph(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    questions, guesses = data["questions"], data["guesses"]
    ids = [node["id"] for node in questions + guesses]
    if any(type(node_id) is not int for node_id in ids) or len(ids) != len(set(ids)):
        raise ValueError("Os IDs dos nós devem ser inteiros e únicos.")
    if not any(question["id"] == 1 for question in questions):
        raise ValueError("A pergunta inicial de ID 1 está ausente.")

    targets = set(ids)
    branches = []
    for question in questions:
        for answer in ("yes", "no"):
            target = question.get(answer)
            if type(target) is not int or target not in targets:
                raise ValueError(f"Destino inválido em {question['id']}.{answer}: {target!r}")
            branches.append({"source": question["id"], "answer": answer, "target": target})

    question_nodes = [
        {key: value for key, value in question.items() if key not in ("yes", "no")}
        for question in questions
    ]
    return question_nodes, guesses, branches


def import_graph(tx, questions, guesses, branches):
    tx.run("""
        UNWIND $questions AS props
        MERGE (n:GameFlaskNode {id: props.id})
        SET n = props, n:Pergunta
        REMOVE n:Palpite
        """, questions=questions).consume()
    tx.run("""
        UNWIND $guesses AS props
        MERGE (n:GameFlaskNode {id: props.id})
        SET n = props, n:Palpite
        REMOVE n:Pergunta
        """, guesses=guesses).consume()
    tx.run("""
        MATCH (n:GameFlaskNode)-[r:RESPOSTA]->(:GameFlaskNode)
        WHERE n.id IN $ids
        DELETE r
        """, ids=[node["id"] for node in questions + guesses]).consume()
    tx.run("""
        UNWIND $branches AS branch
        MATCH (source:GameFlaskNode {id: branch.source})
        MATCH (target:GameFlaskNode {id: branch.target})
        MERGE (source)-[:RESPOSTA {valor: branch.answer}]->(target)
        """, branches=branches).consume()


def main():
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", type=Path,
                        default=Path(os.getenv("QUESTIONS_FILE", ROOT / "questions.json")))
    args = parser.parse_args()
    password = os.getenv("NEO4J_PASSWORD")
    if not password:
        parser.error("Defina NEO4J_PASSWORD no ambiente ou no arquivo .env.")

    questions, guesses, branches = read_graph(args.questions)
    uri = os.getenv("NEO4J_URI", "neo4j://localhost:7687")
    username = os.getenv("NEO4J_USERNAME", "neo4j")
    database = os.getenv("NEO4J_DATABASE", "neo4j")
    with GraphDatabase.driver(uri, auth=(username, password)) as driver:
        with driver.session(database=database) as session:
            session.run("""
                CREATE CONSTRAINT gameflask_node_id IF NOT EXISTS
                FOR (n:GameFlaskNode) REQUIRE n.id IS UNIQUE
                """).consume()
            session.execute_write(import_graph, questions, guesses, branches)
    print(f"Importados {len(questions)} perguntas, {len(guesses)} palpites e {len(branches)} ramos.")


if __name__ == "__main__":
    main()
