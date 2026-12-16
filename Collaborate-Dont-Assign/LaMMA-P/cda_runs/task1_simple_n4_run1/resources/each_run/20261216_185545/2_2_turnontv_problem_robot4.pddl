(define (problem turnontv_problem_robot4)
  (:domain robot4)
  (:objects
    robot4 - robot
    tv - object
    livingroom - object
  )
  (:init
    (at robot4 livingroom)
    (inaction robot4)
  )
  (:goal
    (and 
      (switch-on robot4 tv)
    )
  )
)