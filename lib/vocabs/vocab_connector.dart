import 'dart:io';

import 'package:archive/archive_io.dart';
import 'package:vocab_scroller/application_documents_directory.dart';
import 'package:vocab_scroller/data/connector_manager.dart';
import 'package:vocab_scroller/vocabs/cloudflare_connector.dart';
import 'package:vocab_scroller/vocabs/local_storage_connector.dart';
import 'package:vocab_scroller/vocabs/metadata_connector.dart';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;

const String schemaFileName = 'schema.json.zst';

class VocabConnector {
  final CloudflareConnector _cloudflareConnector = CloudflareConnector();
  final MetadataConnector _metadataConnector = MetadataConnector();
  final LocalStorageConnector _localStorageConnector;

  bool setupDone = false;

  final String vocabPath; // Never ends with a slash, e.g., "chinese/no7z"
  String get url => 'https://vocab-data.davidwesch.de/$vocabPath';
  String get dbFilePath => '$vocabPath/$dbFileName';

  String get dbFileName => serverFileNames.firstWhere(
    (file) => file.endsWith('.db'),
    orElse: () => '',
  );

  late final List<String> serverFileNames;

  VocabConnector(String path)
    : vocabPath = path.endsWith('/')
          ? path.split('/').where((e) => e.isNotEmpty).join('/')
          : path,
      _localStorageConnector = LocalStorageConnector(path);

  Future<void> setup() async {
    if (setupDone) return;
    await _localStorageConnector.setup();
    serverFileNames = await _listServerFiles();
    print("Server files: $serverFileNames");
    print(
      "All files in directory: ${await _localStorageConnector.listFiles()}",
    );
    setupDone = true;
  }

  Future<void> setSyncGoal(
    SyncGoal goal, {
    required void Function(SyncState) setSyncState,
    required SyncState Function() getSyncState,
  }) async {
    // Set syncing to true after download, and set it to false before deletion
    setSyncState(getSyncState().copyWith(isSyncing: true));
    switch (goal) {
      case SyncGoal.syncNothing:
        setSyncState(
          getSyncState().copyWith(syncedDb: false, syncedAudio: false),
        );
        await _deleteEveryLocalFile();
        break;
      case SyncGoal.syncDb:
        final result = await _getDbFile();
        if (!result) {
          break;
        }
        setSyncState(getSyncState().copyWith(syncedDb: true));
        setSyncState(getSyncState().copyWith(syncedAudio: false));
        await _deleteAudioRelated();

        break;
      case SyncGoal.syncAll:
        final dbResult = await _getDbFile();
        if (!dbResult) {
          break;
        }
        setSyncState(getSyncState().copyWith(syncedDb: true));
        final audioResult = await _getAudioRelated();
        if (!audioResult) {
          break;
        }
        setSyncState(getSyncState().copyWith(syncedAudio: true));
        break;
    }
    setSyncState(getSyncState().copyWith(isSyncing: false));
    print(
      'Local files after sync goal change: ${await _localStorageConnector.listFiles(recursive: true)}',
    );
  }

  Future<File> getDatabaseFile() async {
    final dbFile = await _getFile(dbFileName);
    if (dbFile == null) {
      throw Exception('Database file not found or failed to download.');
    }
    return dbFile;
  }

  Future<File> getAudioFile(String filePath) async {
    final localAudioFile = await _getAudioFromLocalStorage(filePath);
    if (localAudioFile != null && localAudioFile.existsSync()) {
      print('Found audio file in local storage: ${localAudioFile.path}');
      return localAudioFile;
    }
    final cloudAudioFile = await _getAudioFromServer(filePath);
    if (cloudAudioFile != null && cloudAudioFile.existsSync()) {
      print('Found audio file in cloud: ${cloudAudioFile.path}');
      return cloudAudioFile;
    }
    print('Audio file not found in local storage or cloud: $filePath');
    throw Exception('Audio file not found: $filePath');
  }

  Future<File?> _getAudioFromServer(String filePath) async {
    try {
      final url =
          "https://vocab-data.davidwesch.de/$vocabPath/$filePath?download=true";
      final response = await http.get(Uri.parse(url));
      if (response.statusCode == 200) {
        final dir = ApplicationDocumentsDirectory.path;
        final file = File('${dir.path}/$vocabPath/$filePath');
        await file.create(recursive: true);
        await file.writeAsBytes(response.bodyBytes);
        return file;
      } else {
        print(
          'Failed to download audio file from server: $url, status code: ${response.statusCode}',
        );
        return null;
      }
    } catch (e) {
      print('Error downloading audio file from server: $filePath, error: $e');
      return null;
    }
  }

  Future<File?> _getAudioFromLocalStorage(String filePath) async {
    final localFile = await _localStorageConnector.getFile(filePath);
    return localFile;
  }

  Future<List<String>> _listServerFiles() async {
    try {
      final List<String> files = await _metadataConnector.getFileList(
        vocabPath,
      );
      return files;
    } catch (e) {
      print('Error fetching file list: $e');
      return [];
    }
  }

  Future<bool> _getAudioRelated() async {
    final schemaResult = await _getSchemaFile();
    if (!schemaResult) {
      return false;
    }
    final Map<String, List<String>> schema = await _localStorageConnector
        .getSchema();
    final audioResult = await _getNotDownloadedAudioFiles(schema);
    await _deleteNotInSchemaAudioFiles(schema);

    await _deleteEveryZipFile();
    return audioResult;
  }

  Future<bool> _getNotDownloadedAudioFiles(
    Map<String, List<String>> schema,
  ) async {
    final Set<String> notDownloadedZips = {};
    for (final entry in schema.entries) {
      final zipFile = entry.key;
      final audioFiles = entry.value;
      for (final audioFile in audioFiles) {
        if (!await _localStorageConnector.isDownloaded(audioFile)) {
          notDownloadedZips.add(zipFile);
          break;
        }
      }
    }
    for (final zipFile in notDownloadedZips) {
      final result = await _downloadAndExtractZip(zipFile);
      if (result == false) {
        return false;
      }
    }
    print('Downloaded and extracted zip files: $notDownloadedZips');
    return true;
  }

  Future<void> _deleteNotInSchemaAudioFiles(
    Map<String, List<String>> schema,
  ) async {
    final Set<String> schemaAudioFiles = {};
    for (final audioFiles in schema.values) {
      schemaAudioFiles.addAll(audioFiles);
    }
    final List<String> localAudioFiles = await _localStorageConnector.listFiles(
      recursive: true,
    );
    for (final localFilePath in localAudioFiles) {
      if (localFilePath.endsWith('.mp3') &&
          !schemaAudioFiles.contains(localFilePath)) {
        await _deleteFile(localFilePath);
        print('Deleted $localFilePath from local storage.');
      }
    }
  }

  Future<bool> _getSchemaFile() async {
    final schemaFile = await _getFile(schemaFileName);
    return schemaFile != null && await schemaFile.exists();
  }

  Future<bool> _getDbFile() async {
    final dbFile = await _getFile(dbFileName);
    return dbFile != null && await dbFile.exists();
  }

  Future<bool> _downloadAndExtractZip(String zipFileName) async {
    final zipFile = await _getFile(zipFileName);
    if (zipFile == null || !await zipFile.exists()) {
      print('Zip file not found after download: $zipFileName');
      return false;
    }
    final bytes = await zipFile.readAsBytes();
    final archive = ZipDecoder().decodeBytes(bytes);
    for (final file in archive) {
      if (file.isFile) {
        try {
          final filename = file.name;
          final Uint8List data = file.content;
          final String localPath =
              '${ApplicationDocumentsDirectory.path.path}/$vocabPath/$filename';
          final localFile = File(localPath);
          await localFile.create(recursive: true);
          await localFile.writeAsBytes(data);
        } catch (e) {
          print('Error extracting file ${file.name} from zip $zipFileName: $e');
          return false;
        }
      }
    }
    return true;
  }

  Future<File?> _getFile(String fileName) async {
    final isDownloaded = await _localStorageConnector.isDownloaded(fileName);
    if (isDownloaded) {
      print('$fileName is already downloaded.');
      final localFile = await _localStorageConnector.getFile(fileName);
      return localFile;
    }
    try {
      print('Downloading $fileName from server...');
      final downloadedFile = await _cloudflareConnector.downloadFile(
        '$vocabPath/$fileName',
      );
      print('Downloaded and saved $fileName to local storage.');
      return downloadedFile;
    } catch (e) {
      print('Error downloading $fileName: $e');
      return null;
    }
  }

  Future<void> _deleteEveryLocalFile() async {
    await _localStorageConnector.deleteAllFiles();
  }

  Future<void> _deleteAudioRelated() async {
    await _deleteSchema();
    await _deleteEveryAudioFile();
    await _deleteEveryZipFile();
  }

  Future<void> _deleteEveryAudioFile() async {
    await _localStorageConnector.deleteAllFiles(extension: '.mp3');
  }

  Future<void> _deleteEveryZipFile() async {
    await _localStorageConnector.deleteAllFiles(extension: '.zip');
  }

  Future<void> _deleteSchema() async {
    final localFiles = await _localStorageConnector.listFiles();
    for (final fileName in localFiles) {
      if (fileName.contains(schemaFileName)) {
        await _deleteFile(fileName);
        print('Deleted $fileName from local storage.');
      }
    }
  }

  Future<void> _deleteFile(String fileName) async {
    await _localStorageConnector.deleteFile(fileName);
  }
}
