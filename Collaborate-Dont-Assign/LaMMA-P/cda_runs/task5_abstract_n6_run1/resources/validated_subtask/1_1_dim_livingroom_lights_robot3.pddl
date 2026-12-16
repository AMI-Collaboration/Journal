(define (problem dim_livingroom_lights_robot3)
  (:domain robot3)
  (:objects
    robot3 - robot
    lightSwitch - object
    livingRoom - object
  )
  
  (:init
    (at robot3 livingRoom)
    (not (inaction robot3))
    (not (switch-off robot3 lightSwitch))
  )
  
  (:goal
    (and
      (switch-off robot3 lightSwitch)
      (not (inaction robot3))
    )
  )
)