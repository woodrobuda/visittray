// Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.
// Research and non-clinical use only. Synthetic data only.

import 'dart:convert';

import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';
import 'package:sqflite_sqlcipher/sqflite.dart';

import '../api/models.dart';
import 'local_store.dart';
import 'outbox.dart';

/// SQLCipher-backed offline cache and outbox. The passphrase lives in Keychain/Keystore.
class SqlCipherLocalStore implements LocalStore {
  SqlCipherLocalStore({required this.passphrase, this.databasePath});

  final String passphrase;
  final String? databasePath;
  Database? _db;

  Database get db {
    final current = _db;
    if (current == null) {
      throw StateError('encrypted store is closed');
    }
    return current;
  }

  @override
  Future<void> open() async {
    final dir = databasePath ?? p.join((await getApplicationDocumentsDirectory()).path, 'visittray.db');
    _db = await openDatabase(
      dir,
      password: passphrase,
      version: 1,
      onCreate: (Database database, int version) async {
        await database.execute('CREATE TABLE kv (k TEXT PRIMARY KEY, v TEXT NOT NULL)');
        await database.execute(
          'CREATE TABLE outbox (id TEXT PRIMARY KEY, body TEXT NOT NULL)',
        );
      },
    );
  }

  Future<void> _put(String key, Object value) async {
    await db.insert('kv', <String, Object?>{'k': key, 'v': json.encode(value)},
        conflictAlgorithm: ConflictAlgorithm.replace);
  }

  Future<Object?> _get(String key) async {
    final rows = await db.query('kv', where: 'k = ?', whereArgs: <Object>[key]);
    if (rows.isEmpty) {
      return null;
    }
    return json.decode(rows.first['v'] as String);
  }

  @override
  Future<void> close() async {
    await _db?.close();
    _db = null;
  }

  @override
  Future<void> savePerson(Person person) => _put('person', person.toJson());

  @override
  Future<Person?> readPerson() async {
    final raw = await _get('person');
    if (raw is Map) {
      return Person.fromJson(Map<String, dynamic>.from(raw));
    }
    return null;
  }

  @override
  Future<void> saveAppointments(List<Appointment> items) =>
      _put('appointments', items.map((Appointment e) => e.toJson()).toList());

  @override
  Future<List<Appointment>> readAppointments() async {
    final raw = await _get('appointments');
    if (raw is List) {
      return raw.map((dynamic e) => Appointment.fromJson(Map<String, dynamic>.from(e as Map))).toList();
    }
    return <Appointment>[];
  }

  @override
  Future<void> saveDocuments(List<ClinicalDocument> items) =>
      _put('documents', items.map((ClinicalDocument e) => e.toJson()).toList());

  @override
  Future<List<ClinicalDocument>> readDocuments() async {
    final raw = await _get('documents');
    if (raw is List) {
      return raw.map((dynamic e) => ClinicalDocument.fromJson(Map<String, dynamic>.from(e as Map))).toList();
    }
    return <ClinicalDocument>[];
  }

  @override
  Future<void> upsertOutbox(OutboxItem item) async {
    await db.insert(
      'outbox',
      <String, Object?>{'id': item.id, 'body': json.encode(item.toJson())},
      conflictAlgorithm: ConflictAlgorithm.replace,
    );
  }

  @override
  Future<List<OutboxItem>> readOutbox() async {
    final rows = await db.query('outbox');
    return rows
        .map((Map<String, Object?> row) => OutboxItem.fromJson(json.decode(row['body'] as String) as Map<String, dynamic>))
        .toList();
  }

  @override
  Future<void> saveCompletedTasks(Set<String> ids) => _put('tasks', ids.toList());

  @override
  Future<Set<String>> readCompletedTasks() async {
    final raw = await _get('tasks');
    if (raw is List) {
      return raw.map((dynamic e) => e.toString()).toSet();
    }
    return <String>{};
  }
}
