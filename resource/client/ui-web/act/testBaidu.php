<?php
require_once __DIR__ . '/_bootstrap.php';
session_write_close();
function onlineStatus(){
    $status = array("OFFLINE", "ONLINE");
    $handle = fsockopen("www.baidu.com",443,$errno,$errstr,2);
    if($handle)
        return $status[1];
    else
        return $status[0];
}

echo onlineStatus();
?>
