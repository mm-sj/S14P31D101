BEGIN TRANSACTION;
CREATE TABLE history (
	id INTEGER NOT NULL, 
	timestamp DATETIME NOT NULL, 
	action VARCHAR NOT NULL, 
	target VARCHAR, 
	arm VARCHAR, 
	status VARCHAR NOT NULL, 
	error_code INTEGER, 
	error_message VARCHAR, 
	task_id VARCHAR, 
	PRIMARY KEY (id)
);
INSERT INTO "history" VALUES(1,'2026-04-30 01:46:24.467880','pick_and_place','물병','left','pending',NULL,NULL,'task_0430_104624');
INSERT INTO "history" VALUES(2,'2026-04-30 01:47:38.177482','pick_and_place','물병','left','pending',NULL,NULL,'task_0430_104738');
INSERT INTO "history" VALUES(3,'2026-04-30 03:42:22.189721','pick_and_place','물병','left','pending',NULL,NULL,'task_0430_124222');
INSERT INTO "history" VALUES(4,'2026-04-30 03:43:03.077236','pick_and_place','물병','left','pending',NULL,NULL,'task_0430_124303');
INSERT INTO "history" VALUES(5,'2026-05-01 00:52:40.889195','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(6,'2026-05-01 00:54:28.592466','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(7,'2026-05-01 00:58:13.310797','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(8,'2026-05-01 00:58:18.795767','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(9,'2026-05-01 00:59:04.129800','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(10,'2026-05-02 14:58:44.370888','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(11,'2026-05-02 14:58:56.761475','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(12,'2026-05-03 14:57:49.583522','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(13,'2026-05-03 14:57:51.631830','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(14,'2026-05-03 14:57:52.845089','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(15,'2026-05-04 00:11:05.437920','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(16,'2026-05-04 00:11:08.889787','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(17,'2026-05-04 00:27:12.958821','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(18,'2026-05-04 00:38:16.565350','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(19,'2026-05-04 00:38:19.051442','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(20,'2026-05-04 00:44:05.002495','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(21,'2026-05-04 00:49:52.420612','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(22,'2026-05-04 00:49:55.817047','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(23,'2026-05-04 00:49:57.167633','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(24,'2026-05-04 00:49:58.800963','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(25,'2026-05-04 00:50:40.840747','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(26,'2026-05-04 01:11:48.585743','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(27,'2026-05-04 01:11:53.146596','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(28,'2026-05-04 01:11:54.714891','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(29,'2026-05-04 01:12:18.195812','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(30,'2026-05-04 01:12:20.726132','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(31,'2026-05-04 01:12:21.982415','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(32,'2026-05-04 01:12:23.109407','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(33,'2026-05-04 01:12:24.438042','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(34,'2026-05-04 01:12:27.947718','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(35,'2026-05-04 01:12:29.559016','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(36,'2026-05-04 01:37:32.015325','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(37,'2026-05-04 01:37:33.781598','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(38,'2026-05-04 01:41:06.357597','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(39,'2026-05-04 01:41:16.989188','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(40,'2026-05-04 01:45:03.965495','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(41,'2026-05-04 01:45:22.807328','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(42,'2026-05-04 06:36:19.049279','grasp','water_bottle','auto','failed',NULL,'Failed to send command to Jetson','task_20260504_153619_71d0');
INSERT INTO "history" VALUES(43,'2026-05-04 06:36:20.608135','grasp','water_bottle','auto','failed',NULL,'Failed to send command to Jetson','task_20260504_153620_6881');
INSERT INTO "history" VALUES(44,'2026-05-04 06:41:57.269270','grasp','water_bottle','auto','failed',NULL,'Failed to send command to Jetson','task_20260504_154157_3a83');
INSERT INTO "history" VALUES(45,'2026-05-04 07:00:48.201467','mode_switch','focus','auto','pending',NULL,NULL,'task_20260504_160048_b492');
INSERT INTO "history" VALUES(46,'2026-05-04 07:00:50.098322','mode_switch','focus','auto','pending',NULL,NULL,'task_20260504_160050_fdc8');
INSERT INTO "history" VALUES(47,'2026-05-04 07:00:59.164119','mode_switch','focus','auto','pending',NULL,NULL,'task_20260504_160059_86e8');
INSERT INTO "history" VALUES(48,'2026-05-04 07:04:33.681976','mode_switch','focus','auto','pending',NULL,NULL,'task_20260504_160433_b633');
INSERT INTO "history" VALUES(49,'2026-05-04 07:16:43.698764','mode_switch','focus','auto','pending',NULL,NULL,'task_20260504_161643_9422');
INSERT INTO "history" VALUES(50,'2026-05-04 07:16:45.613603','mode_switch','focus','auto','pending',NULL,NULL,'task_20260504_161645_40e9');
INSERT INTO "history" VALUES(51,'2026-05-04 07:16:54.241324','mode_switch','game','auto','pending',NULL,NULL,'task_20260504_161654_1d1c');
INSERT INTO "history" VALUES(52,'2026-05-04 07:17:01.541227','mode_switch','movie','auto','pending',NULL,NULL,'task_20260504_161701_14db');
INSERT INTO "history" VALUES(53,'2026-05-04 07:17:13.763955','mode_switch','outing','both','pending',NULL,NULL,'task_20260504_161713_a4e7');
INSERT INTO "history" VALUES(54,'2026-05-04 07:17:26.441629','idle','none','both','pending',NULL,NULL,'task_20260504_161726_4e01');
INSERT INTO "history" VALUES(55,'2026-05-04 07:17:45.290329','grasp','water_bottle','auto','pending',NULL,NULL,'task_20260504_161745_9884');
INSERT INTO "history" VALUES(56,'2026-05-04 07:17:51.450500','idle','none','both','pending',NULL,NULL,'task_20260504_161751_79b5');
INSERT INTO "history" VALUES(57,'2026-05-04 07:20:51.558469','e_stop','none','both','completed',NULL,NULL,'task_20260504_162051_ab80');
INSERT INTO "history" VALUES(58,'2026-05-04 07:20:51.608184','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(59,'2026-05-04 07:24:22.463116','e_stop','none','both','completed',NULL,NULL,'task_20260504_162422_ff55');
INSERT INTO "history" VALUES(60,'2026-05-04 07:24:22.498144','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(61,'2026-05-04 07:24:29.761410','e_stop','none','both','completed',NULL,NULL,'task_20260504_162429_2768');
INSERT INTO "history" VALUES(62,'2026-05-04 07:24:29.798569','E-Stop',NULL,NULL,'cancelled',NULL,'긴급 정지 이벤트 발생 (상태 매니저 자동 감지)',NULL);
INSERT INTO "history" VALUES(63,'2026-05-04 07:38:42.759872','mode_switch','outing','both','pending',NULL,NULL,'task_20260504_163842_5e29');
INSERT INTO "history" VALUES(64,'2026-05-12 03:49:27.988616','mode_switch','focus','auto','failed',NULL,'Failed to send mode_switch to Jetson','mode_20260512_124927_69c1');
INSERT INTO "history" VALUES(65,'2026-05-12 03:49:34.065294','mode_switch','focus','auto','failed',NULL,'Failed to send mode_switch to Jetson','mode_20260512_124934_8361');
INSERT INTO "history" VALUES(66,'2026-05-12 03:50:21.351717','mode_switch','movie','auto','failed',NULL,'Failed to send mode_switch to Jetson','mode_20260512_125021_67a5');
INSERT INTO "history" VALUES(67,'2026-05-12 03:52:32.944855','mode_switch','outing','auto','failed',NULL,'Failed to send mode_switch to Jetson','mode_20260512_125232_0334');
INSERT INTO "history" VALUES(68,'2026-05-12 04:04:48.820058','mode_switch','game','auto','pending',NULL,NULL,'mode_20260512_130448_f536');
INSERT INTO "history" VALUES(69,'2026-05-12 04:04:51.317062','mode_switch','focus','auto','pending',NULL,NULL,'mode_20260512_130451_1b7d');
CREATE TABLE object_mode_positions (
	id INTEGER NOT NULL, 
	object_id INTEGER NOT NULL, 
	mode VARCHAR NOT NULL, 
	home_x FLOAT NOT NULL, 
	home_y FLOAT NOT NULL, 
	home_z FLOAT NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(object_id) REFERENCES objects (id)
);
INSERT INTO "object_mode_positions" VALUES(1,1,'outing',0.1,0.2,0.3,'2026-04-27 08:17:21.717458');
INSERT INTO "object_mode_positions" VALUES(2,2,'outing',0.5,0.6,0.7,'2026-04-27 08:17:21.719687');
CREATE TABLE objects (
	name VARCHAR NOT NULL, 
	class_id INTEGER NOT NULL, 
	home_x FLOAT NOT NULL, 
	home_y FLOAT NOT NULL, 
	home_z FLOAT NOT NULL, 
	displacement_threshold FLOAT NOT NULL, 
	protected BOOLEAN NOT NULL, 
	fragile BOOLEAN NOT NULL, 
	"temporary" BOOLEAN NOT NULL, 
	heavy BOOLEAN NOT NULL, 
	id INTEGER NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
INSERT INTO "objects" VALUES('bottle',0,0.0,0.0,0.0,0.1,0,0,0,0,1,'2026-04-27 08:15:15.473736');
INSERT INTO "objects" VALUES('monitor',1,0.0,0.0,0.0,0.1,0,0,0,0,2,'2026-04-27 08:15:15.474351');
INSERT INTO "objects" VALUES('bottle',0,0.0,0.0,0.0,0.1,0,0,0,0,3,'2026-04-27 08:16:36.910539');
INSERT INTO "objects" VALUES('monitor',1,0.0,0.0,0.0,0.1,0,0,0,0,4,'2026-04-27 08:16:36.910539');
CREATE TABLE posture_history (
	id INTEGER NOT NULL, 
	timestamp DATETIME NOT NULL, 
	main_status VARCHAR NOT NULL, 
	main_mode VARCHAR NOT NULL, 
	pitch_deg FLOAT, 
	cva_mp_mean_deg FLOAT, 
	lean_deg FLOAT, 
	delta_pitch FLOAT, 
	delta_cva FLOAT, 
	calibrated BOOLEAN NOT NULL, 
	PRIMARY KEY (id)
);
INSERT INTO "posture_history" VALUES(1,'2026-04-29 04:52:38.246537','string','string',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(2,'2026-04-29 04:52:45.550155','turtle_neck','abs',35.5,48.2,NULL,NULL,NULL,1);
INSERT INTO "posture_history" VALUES(3,'2026-04-29 04:53:00.211804','turtle_neck','abs',35.5,48.2,NULL,NULL,NULL,1);
INSERT INTO "posture_history" VALUES(4,'2026-05-12 01:31:44.660050','string','string',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(5,'2026-05-12 01:58:45.577968','normal','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(6,'2026-05-12 01:58:46.845753','normal','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(7,'2026-05-12 01:59:36.030749','turtle_neck','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(8,'2026-05-12 01:59:37.130746','turtle_neck','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(9,'2026-05-12 01:59:37.340440','turtle_neck','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(10,'2026-05-12 01:59:37.517536','turtle_neck','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(11,'2026-05-12 01:59:37.741267','turtle_neck','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(12,'2026-05-12 02:00:06.030631','turtle_neck','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(13,'2026-05-12 03:43:30.187917','turtle_neck','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(14,'2026-05-12 03:46:35.778899','turtle_neck','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(15,'2026-05-12 03:46:36.568257','turtle_neck','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(16,'2026-05-12 03:46:37.507692','turtle_neck','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(17,'2026-05-12 03:49:20.685654','turtle_neck','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(18,'2026-05-12 03:49:23.729196','turtle_neck','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(19,'2026-05-12 04:05:05.694875','turtle_neck','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(20,'2026-05-12 04:05:09.243814','turtle_neck','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(21,'2026-05-12 04:05:14.012873','normal','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(22,'2026-05-12 04:05:23.906123','turtle_neck','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(23,'2026-05-12 04:05:40.320256','turtle_neck','focus',0.0,0.0,0.0,0.0,0.0,0);
INSERT INTO "posture_history" VALUES(24,'2026-05-12 04:05:40.953728','turtle_neck','focus',0.0,0.0,0.0,0.0,0.0,0);
COMMIT;
